import asyncio
import json
import subprocess
from pathlib import Path

from starlette.testclient import TestClient

import dropzone_clipper.audio_decode as audio_decode_mod
import dropzone_clipper.mcp_server as mcp_mod
from dropzone_clipper.config import Config, QueueConfig, ServerConfig
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.signals import WordTiming


def _make_tone_and_silence_mp4(out_path: Path, tone_sec: float = 2.0, silence_sec: float = 2.0) -> Path:
    total = tone_sec + silence_sec
    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-f", "lavfi", "-i", f"color=c=black:s=320x240:r=24:d={total:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={tone_sec:.2f}",
        "-f", "lavfi", "-i", f"anullsrc=channel_layout=stereo:sample_rate=48000:d={silence_sec:.2f}",
        "-filter_complex", "[1:a]aformat=channel_layouts=stereo[t];[t][2:a]concat=n=2:v=0:a=1[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    return out_path


def _call_tool_sync(server, name: str, args: dict):
    async def _run():
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


def _parse_mcp_response(resp) -> dict:
    text = resp.text.strip()
    if text.startswith("event:"):
        for line in text.splitlines():
            if line.startswith("data: "):
                return json.loads(line[6:])
    return resp.json()


def test_inspect_audio_end_to_end_tone_silence_and_listen_mp3(tmp_path: Path) -> None:
    clip = _make_tone_and_silence_mp4(tmp_path / "tone_silence.mp4", tone_sec=2.0, silence_sec=2.0)
    listen_mp3 = tmp_path / "qa" / "qa_listen.mp3"

    res = audio_decode_mod.inspect_audio(
        clip,
        transcribe=False,
        extract_listen_mp3=listen_mp3,
    )

    # Fully JSON-serializable
    json.dumps(res)

    assert res["ok"] is True
    assert Path(res["source"]) == clip.resolve()

    stream = res["stream"]
    assert stream["codec"] == "aac"
    assert stream["sample_rate"] == 48000
    assert stream["channels"] == 2
    assert stream["duration"] >= 3.5

    loudness = res["loudness"]
    assert isinstance(loudness["lufs"], float)
    assert isinstance(loudness["true_peak_db"], float)
    assert isinstance(loudness["lra"], float)
    assert isinstance(loudness["peak_level_db"], float)
    assert isinstance(loudness["rms_level_db"], float)
    assert isinstance(loudness["flat_factor"], float)

    vad = res["vad"]
    assert isinstance(vad["speech_segments"], list)
    assert 0.0 <= vad["speech_ratio"] <= 1.0
    assert 35.0 <= vad["silence_pct"] <= 65.0
    assert len(vad["voice_bins"]) >= 3
    for b in vad["voice_bins"]:
        assert isinstance(b["t"], int)
        assert 0.0 <= b["voice_ratio"] <= 1.0
        assert isinstance(b["db"], float)
    # First bin has tone, last bin is silent
    assert vad["voice_bins"][0]["db"] > -30.0
    assert vad["voice_bins"][-1]["db"] <= -45.0

    assert res["asr"]["enabled"] is False
    assert res["asr"]["low_confidence_words"] == []
    assert any("high_silence" in w for w in res["warnings"])

    assert res["listen_audio_path"] == str(listen_mp3.resolve())
    assert listen_mp3.is_file()
    assert listen_mp3.stat().st_size > 1000


def test_inspect_audio_low_confidence_words_and_warnings(tmp_path: Path, monkeypatch) -> None:
    clip = _make_tone_and_silence_mp4(tmp_path / "sample.mp4", tone_sec=2.0, silence_sec=0.5)

    # 30 low-conf words + 2 high-conf words to test sorting & 25-word cap
    fake_words = [
        WordTiming(start=0.1, end=0.3, word="Yo", prob=0.96),
        WordTiming(start=0.4, end=0.7, word="IShowFlip", prob=0.31),
        WordTiming(start=0.8, end=1.0, word="clutched", prob=0.62),
        WordTiming(start=1.1, end=1.4, word="that", prob=0.91),
    ] + [
        WordTiming(start=1.5 + i * 0.05, end=1.54 + i * 0.05, word=f"tok{i}", prob=round(0.4 + i * 0.01, 3))
        for i in range(28)
    ]

    monkeypatch.setattr(audio_decode_mod, "transcribe_audio", lambda *a, **kw: fake_words)
    monkeypatch.setattr(
        audio_decode_mod,
        "_measure_loudness_and_dynamics",
        lambda *a, **kw: {
            "lufs": -9.0,
            "true_peak_db": -0.1,
            "lra": 5.0,
            "peak_level_db": -0.1,
            "rms_level_db": -10.5,
            "flat_factor": 0.0,
            "clipped_samples": 4,
        },
    )

    res = audio_decode_mod.inspect_audio(clip, transcribe=True, low_conf_threshold=0.75)

    asr = res["asr"]
    assert asr["enabled"] is True
    assert asr["word_count"] == len(fake_words)
    assert "IShowFlip" in asr["transcript"]
    assert 0.0 < asr["avg_word_prob"] < 1.0

    low_words = asr["low_confidence_words"]
    assert len(low_words) == 25
    assert low_words[0]["word"] == "IShowFlip"
    assert low_words[0]["prob"] == 0.31
    probs = [w["prob"] for w in low_words]
    assert probs == sorted(probs)
    assert all(p < 0.75 for p in probs)

    joined_warnings = " | ".join(res["warnings"])
    assert "clipping" in joined_warnings
    assert "off_target_loudness" in joined_warnings
    assert "low_confidence_asr" in joined_warnings


def test_inspect_audio_transcribe_error_graceful(tmp_path: Path, monkeypatch) -> None:
    clip = _make_tone_and_silence_mp4(tmp_path / "err.mp4", tone_sec=1.5, silence_sec=0.5)

    def _boom(*args, **kwargs):
        raise RuntimeError("whisper unavailable")

    monkeypatch.setattr(audio_decode_mod, "transcribe_audio", _boom)
    res = audio_decode_mod.inspect_audio(clip, transcribe=True)
    assert res["ok"] is True
    assert "whisper unavailable" in res["asr"]["error"]
    assert any("asr_error" in w for w in res["warnings"])


def test_mcp_inspect_audio_registration_errors_and_remote_guard(tmp_path: Path) -> None:
    clip = _make_tone_and_silence_mp4(tmp_path / "mcp_clip.mp4", tone_sec=1.5, silence_sec=0.5)
    cfg = Config(
        queue=QueueConfig(db_path=str(tmp_path / "jobs.db")),
        server=ServerConfig(
            transport="streamable-http",
            stateless_http=True,
            allowed_hosts=("testserver", "127.0.0.1:*"),
            api_keys={"good_tok": {"user_id": "alice"}},
        ),
        root_dir=tmp_path,
    )
    q = JobQueue(cfg, processor=lambda p: {"ok": True})
    server = mcp_mod.build_server(cfg, queue=q)

    try:
        tools = {t.name: t for t in server._tool_manager.list_tools()}
        assert "inspect_audio" in tools
        ann = tools["inspect_audio"].annotations
        assert ann is not None
        assert ann.read_only_hint is True
        assert ann.destructive_hint is False
        assert ann.idempotent_hint is True
        assert ann.open_world_hint is False

        # Local missing / relative / URL inputs return {"error": ...}
        assert "error" in _call_tool_sync(server, "inspect_audio", {"source": str(tmp_path / "nope.mp4")})
        assert "error" in _call_tool_sync(server, "inspect_audio", {"source": "relative/clip.mp4"})
        assert "error" in _call_tool_sync(server, "inspect_audio", {"source": "https://example.com/v.mp4"})

        # Local valid file works
        ok_res = _call_tool_sync(
            server,
            "inspect_audio",
            {"source": str(clip), "transcribe": False},
        )
        assert ok_res["ok"] is True
        assert ok_res["stream"]["codec"] == "aac"

        # Remote authenticated caller is blocked from local filesystem inspection
        app = server.streamable_http_app(stateless_http=True, transport_security=mcp_mod._build_transport_security(cfg))
        with TestClient(app) as client:
            resp = client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": "Bearer good_tok",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 99,
                    "method": "tools/call",
                    "params": {
                        "name": "inspect_audio",
                        "arguments": {"source": str(clip), "transcribe": False},
                    },
                },
            )
            assert resp.status_code == 200
            data = _parse_mcp_response(resp)["result"]["structuredContent"]
            assert data == {"error": "inspect_audio is only available for local files in local mode"}
    finally:
        q.shutdown(wait=True)


def test_cli_inspect_audio_parser_and_json_output(tmp_path: Path, capsys) -> None:
    import pytest

    import dropzone_clipper as cli_mod

    clip = _make_tone_and_silence_mp4(tmp_path / "cli_clip.mp4", tone_sec=1.5, silence_sec=1.5)
    out_mp3 = tmp_path / "cli_listen.mp3"

    parser = cli_mod.build_parser()
    parsed = parser.parse_args([
        "inspect-audio",
        str(clip),
        "--start", "0.25",
        "--duration", "2.0",
        "--no-transcribe",
        "--low-conf", "0.8",
        "--extract-mp3", str(out_mp3),
        "--json",
    ])
    assert parsed.command == "inspect-audio"
    assert parsed.start == 0.25
    assert parsed.duration == 2.0
    assert parsed.no_transcribe is True
    assert parsed.low_conf == 0.8
    assert parsed.extract_mp3 == str(out_mp3)
    assert parsed.json is True

    cli_mod.main([
        "inspect-audio",
        str(clip),
        "--no-transcribe",
        "--extract-mp3", str(out_mp3),
        "--json",
    ])
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["stream"]["codec"] == "aac"
    assert payload["asr"]["enabled"] is False
    assert Path(payload["listen_audio_path"]) == out_mp3.resolve()
    assert out_mp3.is_file()

    with pytest.raises(SystemExit) as exc_info:
        cli_mod.main(["inspect-audio", str(tmp_path / "missing.mp4"), "--json"])
    assert exc_info.value.code == 1
    err_payload = json.loads(capsys.readouterr().out)
    assert "error" in err_payload

