"""Tests for v3.2.0 pipeline wiring: CLI overrides, SRT/proofread/silence/SFX, cam_box, parallel workers, and real FFmpeg SFX render."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from dropzone_clipper import build_cli_overrides, build_parser
from dropzone_clipper import pipeline as pipeline_mod
from dropzone_clipper.config import BgMusicConfig, CaptionsConfig, Config, ReframeConfig, RenderConfig
from dropzone_clipper.render import render_clip_nvenc
from dropzone_clipper.selector import ClipCandidate
from dropzone_clipper.signals import VideoMeta, WordTiming, has_audio_stream, probe_video


def test_build_cli_overrides_v32_flags_and_omitted_defaults() -> None:
    parser = build_parser()

    # Omitted v3.2 flags must NOT appear in overrides
    base_run = parser.parse_args(["run", "video.mp4"])
    assert build_cli_overrides(base_run) == {}

    base_watch = parser.parse_args(["watch", "./recordings"])
    assert build_cli_overrides(base_watch) == {}

    # All flags enabled on run
    args_all = parser.parse_args([
        "run", "video.mp4",
        "--trim-silence",
        "--sfx",
        "--proofread-captions",
        "--no-srt",
        "--workers", "3",
    ])
    assert build_cli_overrides(args_all) == {
        "render": {
            "trim_silence": True,
            "sfx_enabled": True,
            "render_workers": 3,
        },
        "captions": {
            "llm_proofread": True,
            "export_srt": False,
        },
    }

    # --sfx-preset punchy enables SFX; --sfx-preset none disables SFX
    args_punchy = parser.parse_args(["run", "video.mp4", "--sfx-preset", "punchy"])
    assert build_cli_overrides(args_punchy) == {
        "render": {"sfx_preset": "punchy", "sfx_enabled": True}
    }

    args_none = parser.parse_args(["run", "video.mp4", "--sfx", "--sfx-preset", "none"])
    assert build_cli_overrides(args_none) == {
        "render": {"sfx_preset": "none", "sfx_enabled": False}
    }

    # --workers clamped to 1..4
    args_hi = parser.parse_args(["run", "video.mp4", "--workers", "12"])
    assert build_cli_overrides(args_hi) == {"render": {"render_workers": 4}}

    args_lo = parser.parse_args(["watch", "./recordings", "--workers", "0", "--trim-silence"])
    assert build_cli_overrides(args_lo) == {
        "render": {"trim_silence": True, "render_workers": 1}
    }


def test_render_one_clip_srt_proofread_and_sfx_forwarding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_mp4 = tmp_path / "vod.mp4"
    src_mp4.write_bytes(b"fake")
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    out_mp4 = tmp_path / "out" / "clip1.mp4"

    monkeypatch.setattr(
        pipeline_mod,
        "probe_video",
        lambda _p: VideoMeta(width=1920, height=1080, fps=30.0, duration=20.0),
    )

    proofread_calls: list[dict[str, Any]] = []

    def _fake_proofread(words: list[WordTiming], *, hotwords: tuple[str, ...] = ()) -> list[WordTiming]:
        proofread_calls.append({"count": len(words), "hotwords": hotwords})
        return [
            WordTiming(start=w.start, end=w.end, word="Valorant" if w.word == "valorent" else w.word, prob=0.95)
            for w in words
        ]

    monkeypatch.setattr(pipeline_mod, "proofread_low_confidence_words", _fake_proofread)
    monkeypatch.setattr(
        pipeline_mod,
        "build_punch_zoom_keyframes",
        lambda **kwargs: [(0.0, 1.0), (1.1, 1.08), (1.25, 1.14), (1.8, 1.0), (4.5, 1.14), (5.0, 1.0)],
    )

    render_calls: list[dict[str, Any]] = []

    def _fake_render_clip_nvenc(**kwargs: Any) -> Path:
        render_calls.append(kwargs)
        Path(kwargs["output_path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(kwargs["output_path"]).write_bytes(b"mp4")
        return Path(kwargs["output_path"])

    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _fake_render_clip_nvenc)

    words = [
        WordTiming(start=1.0, end=1.6, word="insane", prob=0.96),
        WordTiming(start=1.7, end=2.3, word="valorent", prob=0.45),
        WordTiming(start=2.4, end=3.0, word="clutch", prob=0.92),
    ]
    audio_bins = [{"t": 1.0, "db": -12.0}, {"t": 2.5, "db": -3.0}]

    cfg_on = Config(
        captions=CaptionsConfig(enabled=True, export_srt=True, llm_proofread=True),
        reframe=ReframeConfig(default_mode="blur", punch_zoom=True),
        render=RenderConfig(sfx_enabled=True, sfx_preset="punchy"),
    )

    res = pipeline_mod._render_one_clip(
        video_path=src_mp4,
        clip_start=0.5,
        clip_end=6.5,
        out_mp4=out_mp4,
        work_dir=work_dir,
        config=cfg_on,
        mode="blur",
        hook="INSANE CLUTCH",
        bg_music=False,
        words=words,
        audio_bins=audio_bins,
    )

    # Proofread ran and updated SRT text
    assert len(proofread_calls) == 1
    srt_path = out_mp4.with_suffix(".srt")
    assert srt_path.is_file()
    srt_text = srt_path.read_text(encoding="utf-8")
    assert "Valorant" in srt_text
    assert "valorent" not in srt_text
    assert res["srt"] == str(srt_path)

    meta_data = json.loads(Path(res["meta"]).read_text(encoding="utf-8"))
    assert meta_data["srt"] == str(srt_path)

    # SFX params forwarded to render_clip_nvenc
    assert len(render_calls) == 1
    assert render_calls[0]["sfx_enabled"] is True
    assert render_calls[0]["sfx_preset"] == "punchy"
    assert render_calls[0]["sfx_hook_time"] == pytest.approx(0.08)
    assert render_calls[0]["sfx_impact_times"] == [1.25, 4.5]

    # When export_srt=False, no .srt file is created
    out_mp4_nosrt = tmp_path / "out" / "clip2.mp4"
    cfg_nosrt = Config(
        captions=CaptionsConfig(enabled=True, export_srt=False, llm_proofread=False),
        reframe=ReframeConfig(default_mode="blur"),
        render=RenderConfig(sfx_enabled=False),
    )
    res2 = pipeline_mod._render_one_clip(
        video_path=src_mp4,
        clip_start=0.5,
        clip_end=6.5,
        out_mp4=out_mp4_nosrt,
        work_dir=work_dir,
        config=cfg_nosrt,
        mode="blur",
        hook="NO SRT",
        bg_music=False,
        words=words,
    )
    assert not out_mp4_nosrt.with_suffix(".srt").exists()
    assert "srt" not in res2
    assert "sfx_enabled" not in render_calls[1]


def test_render_one_clip_silence_jump_cut_remaps_and_records_meta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_mp4 = tmp_path / "vod.mp4"
    src_mp4.write_bytes(b"fake")
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    out_mp4 = tmp_path / "out" / "trimmed_clip.mp4"

    monkeypatch.setattr(
        pipeline_mod,
        "probe_video",
        lambda _p: VideoMeta(width=1920, height=1080, fps=30.0, duration=12.0),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "plan_speech_keep_segments",
        lambda *a, **kw: [(0.0, 2.0), (5.0, 8.0)],
    )

    def _fake_trim(video_path: Path, start: float, keep_segments: Any, output_path: Path, *, fps: int = 30) -> tuple[Path, float]:
        output_path.write_bytes(b"trimmed")
        return output_path, 5.0

    monkeypatch.setattr(pipeline_mod, "trim_source_segment", _fake_trim)

    captured: dict[str, Any] = {}

    def _fake_render_clip_nvenc(**kwargs: Any) -> Path:
        captured.update(kwargs)
        Path(kwargs["output_path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(kwargs["output_path"]).write_bytes(b"mp4")
        return Path(kwargs["output_path"])

    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _fake_render_clip_nvenc)

    cfg = Config(
        captions=CaptionsConfig(enabled=True, export_srt=True),
        reframe=ReframeConfig(default_mode="blur"),
        render=RenderConfig(trim_silence=True, min_silence_sec=0.7),
    )
    words = [
        WordTiming(start=10.5, end=11.5, word="first", prob=0.95),
        WordTiming(start=15.5, end=16.5, word="second", prob=0.95),
    ]
    res = pipeline_mod._render_one_clip(
        video_path=src_mp4,
        clip_start=10.0,
        clip_end=18.0,
        out_mp4=out_mp4,
        work_dir=work_dir,
        config=cfg,
        mode="blur",
        bg_music=False,
        words=words,
    )

    assert captured["start"] == 0.0
    assert captured["duration"] == pytest.approx(5.0)
    assert Path(captured["video_path"]).name == "trimmed_clip.trimmed.mp4"
    meta_data = json.loads(Path(res["meta"]).read_text(encoding="utf-8"))
    assert meta_data["silence_trimmed_sec"] == pytest.approx(3.0)
    srt_text = out_mp4.with_suffix(".srt").read_text(encoding="utf-8")
    assert "first" in srt_text and "second" in srt_text
    # Temp trimmed intermediate cleaned up
    assert not (work_dir / "trimmed_clip.trimmed.mp4").exists()


def test_render_segment_cam_box_valid_and_invalid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_mp4 = tmp_path / "clip.mp4"
    src_mp4.write_bytes(b"fake")
    cfg = Config()

    bad = pipeline_mod.render_segment(
        source=str(src_mp4),
        start=0.0,
        end=5.0,
        config=cfg,
        no_asr=True,
        cam_box="10,20,0,200",
    )
    assert "error" in bad and "cam_box" in bad["error"]

    bad2 = pipeline_mod.render_segment(
        source=str(src_mp4),
        start=0.0,
        end=5.0,
        config=cfg,
        no_asr=True,
        cam_box="not,a,box",
    )
    assert "error" in bad2 and "cam_box" in bad2["error"]

    seen_cam_box: list[Any] = []

    def _fake_render_one(**kwargs: Any) -> dict[str, Any]:
        seen_cam_box.append(kwargs.get("cam_box_tuple"))
        return {
            "clip": str(kwargs["out_mp4"]),
            "meta": str(Path(kwargs["out_mp4"]).with_suffix(".meta.json")),
            "cam_box": list(kwargs["cam_box_tuple"]) if kwargs.get("cam_box_tuple") else None,
        }

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)

    ok = pipeline_mod.render_segment(
        source=str(src_mp4),
        start=1.0,
        end=6.0,
        config=cfg,
        mode="greenscreen",
        no_asr=True,
        work_dir=tmp_path / "work",
        output_dir=tmp_path / "out",
        cam_box="10,20,300,200",
    )
    assert ok["ok"] is True
    assert seen_cam_box == [(10, 20, 300, 200)]
    assert ok["cam_box"] == [10, 20, 300, 200]


def test_run_pipeline_parallel_workers_concurrent_and_preserves_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_mp4 = tmp_path / "vod.mp4"
    src_mp4.write_bytes(b"fake")

    cands = [
        ClipCandidate(start=0.0, end=10.0, peak=5.0, score=90.0, score_breakdown={"virality": 92.0}, hook="H1"),
        ClipCandidate(start=20.0, end=30.0, peak=25.0, score=85.0, score_breakdown={"virality": 86.0}, hook="H2"),
        ClipCandidate(start=40.0, end=50.0, peak=45.0, score=80.0, score_breakdown={"virality": 81.0}, hook="H3"),
    ]

    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **kwargs: (VideoMeta(width=1920, height=1080, fps=30.0, duration=60.0), [], [], []),
    )
    monkeypatch.setattr(pipeline_mod, "_select_candidates", lambda **kwargs: cands)

    active = 0
    max_active = 0
    active_lock = threading.Lock()
    both_running = threading.Event()
    locks_seen: list[Any] = []
    done_callbacks: list[str] = []

    def _fake_render_one(**kwargs: Any) -> dict[str, Any]:
        nonlocal active, max_active
        clip_idx = int(kwargs["clip_index"])
        locks_seen.append(kwargs.get("yolo_lock"))
        with active_lock:
            active += 1
            if active > max_active:
                max_active = active
            if active >= 2:
                both_running.set()
        # Ensure first clip intentionally finishes slower than second clip so order preservation is tested
        both_running.wait(timeout=1.0)
        if clip_idx == 0:
            time.sleep(0.12)
        elif clip_idx == 1:
            time.sleep(0.02)
        else:
            time.sleep(0.05)
        with active_lock:
            active -= 1
        out_mp4 = Path(kwargs["out_mp4"])
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        out_mp4.write_bytes(b"mp4")
        return {
            "clip": str(out_mp4),
            "meta": "",
            "start": kwargs["clip_start"],
            "end": kwargs["clip_end"],
            "score": kwargs["score"],
            "hook": kwargs["hook"],
            "virality": kwargs["virality"],
            "virality_rank": kwargs["virality_rank"],
            "highlighted": kwargs["highlighted"],
            "badge": kwargs["badge"],
        }

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)

    cfg = Config(
        reframe=ReframeConfig(default_mode="blur"),
        render=RenderConfig(render_workers=2),
    )
    res = pipeline_mod.run_pipeline(
        source=str(src_mp4),
        config=cfg,
        mode="blur",
        no_asr=True,
        work_dir=tmp_path / "work",
        output_dir=tmp_path / "out",
        on_clip_done=lambda item: done_callbacks.append(item["hook"]),
    )

    assert res["ok"] is True
    assert max_active >= 2, "Expected at least 2 clips rendering concurrently"
    assert [c["hook"] for c in res["clips"]] == ["H1", "H2", "H3"]
    assert [c["start"] for c in res["clips"]] == [0.0, 20.0, 40.0]
    assert len(done_callbacks) == 3
    # Same shared lock instance passed to all workers
    assert len(locks_seen) == 3
    assert locks_seen[0] is not None
    assert all(lk is locks_seen[0] for lk in locks_seen)


def test_render_clip_nvenc_real_ffmpeg_sfx_produces_valid_mp4(tmp_path: Path) -> None:
    src_mp4 = tmp_path / "synth.mp4"
    out_mp4 = tmp_path / "rendered_sfx.mp4"

    # Generate a 2.5s synthetic 640x360 video with 440Hz stereo audio
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=navy:s=640x360:r=24:d=2.5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(src_mp4),
        ],
        check=True,
    )

    ren_cfg = RenderConfig(
        width=360,
        height=640,
        fps=24,
        encoder="libx264",
        fallback_encoder="libx264",
        x264_preset="ultrafast",
        cq=28,
        loudnorm_enabled=True,
        limiter_enabled=True,
        sfx_enabled=True,
        sfx_preset="subtle",
    )

    result = render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=2.2,
        layout_filter="scale=360:640:force_original_aspect_ratio=increase,crop=360:640",
        ass_path=None,
        output_path=out_mp4,
        fps=24,
        render_config=ren_cfg,
        bg_music_config=None,
        captions_enabled=False,
        sfx_enabled=True,
        sfx_preset="subtle",
        sfx_hook_time=0.08,
        sfx_impact_times=[1.2],
    )

    assert result == out_mp4
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    assert has_audio_stream(out_mp4) is True
    meta = probe_video(out_mp4)
    assert meta.width == 360
    assert meta.height == 640
    assert meta.duration >= 1.8

    # Also verify SFX + ambient BG music ducking path in real FFmpeg
    out_mp4_bg = tmp_path / "rendered_sfx_bg.mp4"
    bg_cfg = BgMusicConfig(enabled=True, track_dir=str(tmp_path / "no_music"), preset="ambient_brown")
    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=2.2,
        layout_filter="scale=360:640:force_original_aspect_ratio=increase,crop=360:640",
        ass_path=None,
        output_path=out_mp4_bg,
        fps=24,
        render_config=ren_cfg,
        bg_music_config=bg_cfg,
        captions_enabled=False,
        sfx_enabled=True,
        sfx_preset="punchy",
        sfx_hook_time=0.08,
        sfx_impact_times=[1.2],
    )
    assert out_mp4_bg.is_file() and out_mp4_bg.stat().st_size > 1000
    assert has_audio_stream(out_mp4_bg) is True
