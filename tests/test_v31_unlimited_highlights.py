"""Tests for unlimited viral highlight detection + Top-5 Virality Score highlighting."""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

import dropzone_clipper as cli_mod
import dropzone_clipper.mcp_server as mcp_mod
import dropzone_clipper.pipeline as pipeline_mod
from dropzone_clipper.config import (
    Config,
    DetectionConfig,
    PathsConfig,
    QueueConfig,
    config_to_dict,
    load_config,
)
from dropzone_clipper.queue import JobQueue
from dropzone_clipper.selector import (
    apply_virality_highlights,
    rank_and_highlight_candidates,
    score_windows,
    select_chat_spike_windows,
    select_heatmap_peak_windows,
)
from dropzone_clipper.signals import VideoMeta, WordTiming
from dropzone_clipper.ui_server import create_ui_server, shutdown_ui_server


def _call_mcp_tool(server: Any, name: str, args: dict[str, Any]) -> Any:
    async def _run() -> Any:
        res = await server.call_tool(name, args)
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    return asyncio.run(_run())


def _build_seven_peak_audio(duration: int = 800) -> list[dict[str, float]]:
    """Build 800s audio timeline with 7 well-spaced high-energy peaks (different dB levels)."""
    peak_specs = [
        (50, -2.0),
        (160, -3.0),
        (270, -4.0),
        (380, -5.0),
        (490, -6.0),
        (600, -7.0),
        (710, -8.0),
    ]
    bins: list[dict[str, float]] = []
    for t in range(duration):
        db = -34.0
        centroid = 800.0
        for center, peak_db in peak_specs:
            if center - 6 <= t <= center + 6:
                db = peak_db
                centroid = 2200.0
                break
        bins.append({"t": float(t), "db": db, "centroid": centroid})
    return bins


def test_default_config_unlimited_and_highlight_fields() -> None:
    cfg = Config()
    assert cfg.detection.max_clips == 0
    assert cfg.detection.min_virality_score == 45.0
    assert cfg.detection.highlight_top_k == 5

    as_dict = config_to_dict(cfg)
    assert as_dict["detection"]["max_clips"] == 0
    assert as_dict["detection"]["min_virality_score"] == 45.0
    assert as_dict["detection"]["highlight_top_k"] == 5

    repo_root = Path(__file__).resolve().parents[1]
    assert (repo_root / "config.example.json").is_file()
    for cfg_path in [
        repo_root / name
        for name in ("config.example.json", "config.json")
        if (repo_root / name).is_file()
    ]:
        loaded = load_config(cfg_path, root_dir=repo_root)
        assert loaded.detection.max_clips == 0
        assert loaded.detection.min_virality_score == 45.0
        assert loaded.detection.highlight_top_k == 5


def test_score_windows_unlimited_returns_all_seven_peaks_and_flat_fallback() -> None:
    audio_bins = _build_seven_peak_audio(800)
    det = DetectionConfig(
        max_clips=0,
        min_virality_score=45.0,
        min_gap_sec=30.0,
        pre_padding_sec=2.0,
        post_padding_sec=2.0,
        snap_to_sentence=False,
    )
    clips = score_windows(
        duration=800.0,
        scenes=[],
        audio_bins=audio_bins,
        words=[],
        clip_len=25.0,
        max_clips=0,
        detection=det,
    )
    assert len(clips) == 7
    assert all(c.score_breakdown["virality"] >= 45.0 for c in clips)

    # Explicit cap still works
    capped = score_windows(
        duration=800.0,
        scenes=[],
        audio_bins=audio_bins,
        words=[],
        clip_len=25.0,
        max_clips=3,
        detection=det,
    )
    assert len(capped) == 3

    # Flat audio with duration > 0 still returns at least 1 fallback peak in unlimited mode
    flat_audio = [{"t": float(t), "db": -30.0, "centroid": 900.0} for t in range(120)]
    fallback = score_windows(
        duration=120.0,
        scenes=[],
        audio_bins=flat_audio,
        words=[],
        clip_len=25.0,
        max_clips=0,
        detection=det,
    )
    assert len(fallback) == 1


def test_score_windows_unlimited_keeps_all_voice_bookmarks_uncapped() -> None:
    duration = 600.0
    audio_bins = [{"t": float(t), "db": -32.0, "centroid": 900.0} for t in range(int(duration))]
    words: list[WordTiming] = []
    for idx, t in enumerate((40.0, 140.0, 240.0, 340.0, 440.0, 540.0), start=1):
        words.append(WordTiming(t, t + 0.4, "clip", 0.99))
        words.append(WordTiming(t + 0.5, t + 0.9, "that!", 0.99))

    det = DetectionConfig(max_clips=0, min_gap_sec=20.0, snap_to_sentence=False)
    clips = score_windows(
        duration=duration,
        scenes=[],
        audio_bins=audio_bins,
        words=words,
        clip_len=25.0,
        max_clips=0,
        detection=det,
    )
    bm_clips = [c for c in clips if c.reason == "voice_bookmark"]
    assert len(bm_clips) == 6


def test_select_heatmap_peak_windows_unlimited_returns_all_eight_peaks_and_top1_fallback() -> None:
    heatmap = [
        {"t": 100.0 + i * 150.0, "value": round(1.0 - i * 0.06, 2)}
        for i in range(8)
    ] + [
        {"t": 1600.0, "value": 0.25},
        {"t": 1800.0, "value": 0.10},
    ]
    cands = select_heatmap_peak_windows(
        heatmap=heatmap,
        duration=2000.0,
        top_k=0,
        clip_len=30.0,
        min_gap_sec=45.0,
        min_virality_score=45.0,
    )
    assert len(cands) == 8
    assert all(c.score_breakdown["virality"] >= 45.0 for c in cands)

    # When all heatmap peaks are below threshold, keep at least the top 1 peak
    weak_hm = [
        {"t": 100.0, "value": 0.20},
        {"t": 300.0, "value": 0.35},
        {"t": 500.0, "value": 0.10},
    ]
    weak_cands = select_heatmap_peak_windows(
        heatmap=weak_hm,
        duration=600.0,
        top_k=0,
        clip_len=30.0,
        min_gap_sec=45.0,
        min_virality_score=45.0,
    )
    assert len(weak_cands) == 1
    assert weak_cands[0].score_breakdown["virality"] == pytest.approx(35.0)


def test_select_chat_spike_windows_unlimited_filters_by_z_and_virality() -> None:
    chat_bins = [
        {"t": 60.0 + i * 100.0, "count": 30, "weighted": 70.0, "hype_count": 8, "z": 3.2 - i * 0.2}
        for i in range(6)
    ] + [
        {"t": 800.0, "count": 1, "weighted": 1.0, "hype_count": 0, "z": 0.1},
    ]
    cands = select_chat_spike_windows(
        chat_bins=chat_bins,
        duration=900.0,
        clip_len=25.0,
        pre_roll=15.0,
        max_clips=0,
        min_gap_sec=30.0,
        chat_spike_z=1.5,
        min_virality_score=45.0,
    )
    assert len(cands) == 6


def test_apply_virality_highlights_ranks_eight_clips_and_highlights_top_five() -> None:
    items = [
        {"id": "c1", "start": 10.0, "score": 5.0, "score_breakdown": {"virality": 62.0}},
        {"id": "c2", "start": 80.0, "score": 9.0, "score_breakdown": {"virality": 96.5}},
        {"id": "c3", "start": 150.0, "score": 4.0, "score_breakdown": {"virality": 48.0}},
        {"id": "c4", "start": 220.0, "score": 8.0, "score_breakdown": {"virality": 88.0}},
        {"id": "c5", "start": 290.0, "score": 7.0, "score_breakdown": {"virality": 77.5}},
        {"id": "c6", "start": 360.0, "score": 3.0, "score_breakdown": {"virality": 46.0}},
        {"id": "c7", "start": 430.0, "score": 8.5, "score_breakdown": {"virality": 91.0}},
        {"id": "c8", "start": 500.0, "score": 6.5, "score_breakdown": {"virality": 71.0}},
    ]
    ranked = apply_virality_highlights(items, highlight_top_k=5)
    assert len(ranked) == 8
    assert [r["id"] for r in ranked] == ["c2", "c7", "c4", "c5", "c8", "c1", "c3", "c6"]
    assert [r["virality_rank"] for r in ranked] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert [r["virality"] for r in ranked] == [96.5, 91.0, 88.0, 77.5, 71.0, 62.0, 48.0, 46.0]

    for r in ranked[:5]:
        assert r["highlighted"] is True
        assert r["badge"] == "TOP 5"
    for r in ranked[5:]:
        assert r["highlighted"] is False
        assert r["badge"] == ""


def test_detect_highlights_unlimited_vs_explicit_cap_and_cli_badge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake-video")
    audio_bins = _build_seven_peak_audio(800)

    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **_kw: (VideoMeta(1920, 1080, 30.0, 800.0), [], audio_bins, []),
    )
    cfg = Config(
        detection=DetectionConfig(
            max_clips=0,
            min_virality_score=45.0,
            highlight_top_k=5,
            min_gap_sec=30.0,
            pre_padding_sec=2.0,
            post_padding_sec=2.0,
            snap_to_sentence=False,
        ),
        paths=PathsConfig(work_dir=str(tmp_path / "work")),
        root_dir=tmp_path,
    )

    # Unlimited default returns all 7 viral clips and highlights top 5
    res = pipeline_mod.detect_highlights(str(vid), cfg, clip_len=25.0)
    assert res["ok"] is True
    assert res["unlimited"] is True
    assert res["highlight_top_k"] == 5
    assert len(res["candidates"]) == 7
    assert len(res["highlighted_clips"]) == 5
    assert all(c["highlighted"] and c["badge"] == "TOP 5" for c in res["highlighted_clips"])
    assert [c["virality_rank"] for c in res["candidates"]] == [1, 2, 3, 4, 5, 6, 7]
    assert all(not c["highlighted"] and c["badge"] == "" for c in res["candidates"][5:])

    # Explicit max_clips=2 still caps to 2
    capped = pipeline_mod.detect_highlights(str(vid), cfg, max_clips=2, clip_len=25.0)
    assert capped["ok"] is True
    assert capped["unlimited"] is False
    assert len(capped["candidates"]) == 2
    assert len(capped["highlighted_clips"]) == 2

    # CLI `--top 0` prints [★ TOP 5] badge and virality score
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(json.dumps(config_to_dict(cfg)), encoding="utf-8")
    cli_mod.main(["detect", str(vid), "--config", str(cfg_file), "--top", "0", "--len", "25"])
    out = capsys.readouterr().out
    assert "[★ TOP 5]" in out
    assert "virality=" in out
    assert "(#1)" in out
    assert "(#7)" in out


def test_run_pipeline_persists_virality_and_highlights_in_meta_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vid = tmp_path / "vod.mp4"
    vid.write_bytes(b"fake-video")
    work_dir = tmp_path / "work"
    out_dir = tmp_path / "out"
    audio_bins = _build_seven_peak_audio(800)

    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **_kw: (VideoMeta(1920, 1080, 30.0, 800.0), [], audio_bins, []),
    )

    def _fake_render_one(**kw: Any) -> dict[str, Any]:
        out_mp4: Path = kw["out_mp4"]
        out_mp4.write_bytes(b"mp4")
        meta_path = out_mp4.with_suffix(".meta.json")
        meta_path.write_text(json.dumps({"hook": kw.get("hook", "")}), encoding="utf-8")
        return {
            "clip": str(out_mp4),
            "meta": str(meta_path),
            "start": kw["clip_start"],
            "end": kw["clip_end"],
            "score": kw["score"],
            "score_breakdown": kw["score_breakdown"],
            "hook": kw.get("hook") or "VIRAL MOMENT",
            "mode": "blur",
            "cam_box": None,
        }

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)
    cfg = Config(
        detection=DetectionConfig(
            max_clips=0,
            min_virality_score=45.0,
            highlight_top_k=5,
            min_gap_sec=30.0,
            pre_padding_sec=2.0,
            post_padding_sec=2.0,
            snap_to_sentence=False,
        ),
        paths=PathsConfig(work_dir=str(work_dir), output_dir=str(out_dir)),
        root_dir=tmp_path,
    )
    res = pipeline_mod.run_pipeline(str(vid), cfg, mode="blur", clip_len=25.0)
    assert res["ok"] is True
    assert res["unlimited"] is True
    assert res["highlight_top_k"] == 5
    assert len(res["clips"]) == 7
    assert len(res["highlighted_clips"]) == 5

    # Verify meta.json persistence on highlighted (#1) and non-highlighted (#7) clips
    meta_first = json.loads(Path(res["clips"][0]["meta"]).read_text(encoding="utf-8"))
    assert meta_first["virality_rank"] == 1
    assert meta_first["highlighted"] is True
    assert meta_first["badge"] == "TOP 5"
    assert meta_first["virality"] >= 45.0

    meta_last = json.loads(Path(res["clips"][-1]["meta"]).read_text(encoding="utf-8"))
    assert meta_last["virality_rank"] == 7
    assert meta_last["highlighted"] is False
    assert meta_last["badge"] == ""


def test_mcp_and_ui_server_accept_max_clips_zero_and_render_top5_badge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"00")
    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)

    # MCP server accepts max_clips=0 and rejects max_clips=-1
    captured: dict[str, Any] = {}
    q = JobQueue(cfg, processor=lambda p: {"ok": True, "clips": []})

    def _fake_detect(source: str, config: Config, **kw: Any) -> dict[str, Any]:
        captured["detect_max_clips"] = kw.get("max_clips")
        return {"ok": True, "candidates": [], "highlighted_clips": []}

    monkeypatch.setattr(mcp_mod, "pipeline_detect_highlights", _fake_detect)
    server = mcp_mod.build_server(cfg, queue=q)
    try:
        sub_zero = _call_mcp_tool(server, "submit_clip_job", {"source": str(vid), "max_clips": 0})
        assert sub_zero.get("ok") is True
        sub_neg = _call_mcp_tool(server, "submit_clip_job", {"source": str(vid), "max_clips": -1})
        assert "error" in sub_neg

        det_zero = _call_mcp_tool(server, "detect_highlights", {"source": str(vid), "max_clips": 0})
        assert det_zero.get("ok") is True
        assert captured["detect_max_clips"] == 0
        det_neg = _call_mcp_tool(server, "detect_highlights", {"source": str(vid), "max_clips": -2})
        assert "error" in det_neg
    finally:
        q.shutdown(wait=True)

    # UI server accepts max_clips=0, rejects -1, and renders highlighted TOP 5 markup
    ui_q = JobQueue(cfg, processor=lambda _p: {"ok": True, "clips": []})
    ui_srv = create_ui_server(cfg, host="127.0.0.1", port=0, queue=ui_q)
    port = ui_srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    t = threading.Thread(target=ui_srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"{base}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        assert 'placeholder="0 = unlimited"' in html
        assert ".clip-card.highlighted" in html
        assert "top-badge" in html

        req_ok = urllib.request.Request(
            f"{base}/api/jobs",
            data=json.dumps({"source": str(vid), "max_clips": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=5) as resp:
            assert resp.status == 202
            body = json.loads(resp.read().decode("utf-8"))
            assert body["ok"] is True

        req_bad = urllib.request.Request(
            f"{base}/api/jobs",
            data=json.dumps({"source": str(vid), "max_clips": -1}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req_bad, timeout=5)
        assert exc.value.code == 400
    finally:
        shutdown_ui_server(ui_srv)
        t.join(timeout=2.0)
        ui_q.shutdown(wait=True)
