"""Tests for v3.2 Smart split (with dual fallback) and Experimental dynamic mid-clip fullscreen switching."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

import dropzone_clipper.pipeline as pipeline_mod
import dropzone_clipper.reframe as reframe_mod
import dropzone_clipper.render as render_mod
from dropzone_clipper.config import CaptionsConfig, Config, QueueConfig, RenderConfig
from dropzone_clipper.reframe import (
    LayoutSegment,
    build_blur_stack_filter,
    build_fullscreen_cam_filter,
    build_smart_split_filter,
    compute_facecam_motion_bins,
    parse_layout_cuts,
    plan_dynamic_layout_segments,
    render_pip_overlay_assets,
)
from dropzone_clipper.render import render_clip_nvenc, write_ass_captions
from dropzone_clipper.signals import VideoMeta, WordTiming, has_audio_stream, probe_video


def _write_synthetic_motion_mp4(
    out_path: Path,
    *,
    width: int = 640,
    height: int = 360,
    fps: int = 10,
    duration: float = 15.0,
    cam_box: tuple[int, int, int, int] = (20, 20, 160, 120),
    active_windows: list[tuple[float, float]] = ((6.0, 10.0),),
) -> Path:
    """Generate a lightweight synthetic MP4 where only cam_box moves violently during active_windows."""
    cx, cy, cw, ch = cam_box
    total_frames = int(round(duration * fps))
    raw_frames = bytearray()
    rng = np.random.default_rng(42)

    base = np.full((height, width, 3), (40, 40, 50), dtype=np.uint8)
    base[cy : cy + ch, cx : cx + cw] = (60, 80, 90)

    for idx in range(total_frames):
        t = idx / float(fps)
        frame = base.copy()
        if any(s <= t < e for s, e in active_windows):
            # Alternate bright/dark high-contrast random patterns inside facecam box
            if idx % 2 == 0:
                frame[cy : cy + ch, cx : cx + cw] = rng.integers(180, 255, size=(ch, cw, 3), dtype=np.uint8)
            else:
                frame[cy : cy + ch, cx : cx + cw] = rng.integers(0, 50, size=(ch, cw, 3), dtype=np.uint8)
        raw_frames.extend(frame.tobytes())

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24",
        "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "-",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(out_path),
    ]
    subprocess.run(cmd, input=bytes(raw_frames), check=True)
    return out_path


def test_parse_layout_cuts_contiguous_aliases_and_malformed() -> None:
    segs = parse_layout_cuts("0:pip,11.5:fullscreen,16.5:pip", duration=30.0)
    assert len(segs) == 3
    assert [(s.start, s.end, s.mode) for s in segs] == [
        (0.0, 11.5, "pip"),
        (11.5, 16.5, "fullscreen"),
        (16.5, 30.0, "pip"),
    ]
    assert segs[1].to_dict() == {
        "start": 11.5,
        "end": 16.5,
        "mode": "fullscreen",
        "reason": "manual",
    }

    # Aliases, unsorted order, malformed tokens, out-of-range timestamps, missing t=0 prefix
    messy = parse_layout_cuts("bad_token, 12:greenscreen, 5:cam, , -2:pip, 7:track, 99:fullscreen, x:y", duration=20.0)
    assert messy[0].start == 0.0
    assert messy[-1].end == 20.0
    # Adjacent cam + track normalize to fullscreen and merge cleanly
    assert [(s.start, s.end, s.mode) for s in messy] == [
        (0.0, 5.0, "pip"),
        (5.0, 12.0, "fullscreen"),
        (12.0, 20.0, "pip"),
    ]

    # Empty/all-malformed falls back to single base segment
    fallback = parse_layout_cuts("   , invalid, :pip", duration=12.0, default_mode="greenscreen")
    assert len(fallback) == 1
    assert (fallback[0].start, fallback[0].end, fallback[0].mode) == (0.0, 12.0, "pip")


def test_plan_dynamic_layout_segments_reaction_spike_and_hysteresis(tmp_path: Path) -> None:
    cam_box = (20, 20, 160, 120)
    vid = _write_synthetic_motion_mp4(
        tmp_path / "reaction.mp4",
        duration=15.0,
        cam_box=cam_box,
        active_windows=[(6.0, 10.0)],
    )

    bins = compute_facecam_motion_bins(vid, 0.0, 15.0, cam_box, sample_fps=4.0)
    assert len(bins) >= 25
    calm_vals = [b["motion"] for b in bins if b["t"] < 5.0 or b["t"] >= 11.0]
    peak_vals = [b["motion"] for b in bins if 6.0 <= b["t"] < 10.0]
    assert max(peak_vals) > max(calm_vals) * 5.0 + 0.05

    words = [
        WordTiming(start=5.0, end=5.4, word="wait"),
        WordTiming(start=5.6, end=6.2, word="no"),
        WordTiming(start=10.5, end=10.9, word="way"),
        WordTiming(start=11.0, end=11.4, word="bro"),
    ]
    segs = plan_dynamic_layout_segments(
        vid,
        0.0,
        15.0,
        cam_box=cam_box,
        words=words,
        min_segment_sec=2.5,
        max_switches=2,
    )
    assert [s.mode for s in segs] == ["pip", "fullscreen", "pip"]
    assert segs[0].start == 0.0
    assert segs[-1].end == 15.0
    for prev, nxt in zip(segs, segs[1:]):
        assert prev.end == pytest.approx(nxt.start, abs=1e-3)
    full_seg = segs[1]
    assert full_seg.end - full_seg.start >= 2.5
    assert full_seg.start <= 6.2
    assert full_seg.end >= 9.5

    # Manual cuts override automatic planning
    manual = plan_dynamic_layout_segments(
        vid,
        0.0,
        15.0,
        cam_box=cam_box,
        manual_cuts="0:pip,4:fullscreen,8:pip",
    )
    assert [(s.start, s.end, s.mode) for s in manual] == [
        (0.0, 4.0, "pip"),
        (4.0, 8.0, "fullscreen"),
        (8.0, 15.0, "pip"),
    ]

    # None cam_box or short duration stays pip
    assert plan_dynamic_layout_segments(vid, 0.0, 15.0, cam_box=None) == [LayoutSegment(0.0, 15.0, "pip", "base")]
    assert plan_dynamic_layout_segments(vid, 0.0, 4.0, cam_box=cam_box, min_segment_sec=2.5) == [
        LayoutSegment(0.0, 4.0, "pip", "base")
    ]

    # Hysteresis: 3 spikes capped at max_switches=2 with >= 3.0s gap between fullscreen windows
    vid_multi = _write_synthetic_motion_mp4(
        tmp_path / "multi_reaction.mp4",
        duration=26.0,
        cam_box=cam_box,
        active_windows=[(3.0, 5.5), (11.0, 13.5), (19.0, 21.5)],
    )
    multi_segs = plan_dynamic_layout_segments(
        vid_multi,
        0.0,
        26.0,
        cam_box=cam_box,
        min_segment_sec=2.5,
        max_switches=2,
    )
    full_segs = [s for s in multi_segs if s.mode == "fullscreen"]
    assert 1 <= len(full_segs) <= 2
    if len(full_segs) == 2:
        assert full_segs[1].start - full_segs[0].end >= 3.0 - 1e-3


def test_build_smart_split_filter_cam_vs_dual_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_mp4 = tmp_path / "split_src.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=0.6:size=1280x720:rate=15",
            "-c:v", "libx264", "-preset", "ultrafast",
            str(src_mp4),
        ],
        check=True,
    )

    # 1. Explicit cam_box -> split_cam (with optional game_track_filter embedded)
    cam_box = (16, 480, 320, 220)
    track_chain = "sendcmd=f=track.sendcmd,crop=700:720:0:0,scale=1080:1248"
    flt, variant, used_cam = build_smart_split_filter(
        src_mp4, 0.0, 0.6, cam_box=cam_box, game_track_filter=track_chain
    )
    assert variant == "split_cam"
    assert used_cam == cam_box
    assert "crop=320:220:16:480" in flt
    assert f"[game]{track_chain}[game2];" in flt
    assert "vstack=inputs=2" in flt

    # 2. prefer_dual=True bypasses cam_box -> dual_fallback
    flt_dual, variant_dual, used_dual = build_smart_split_filter(
        src_mp4, 0.0, 0.6, cam_box=cam_box, prefer_dual=True
    )
    assert variant_dual == "dual_fallback"
    assert used_dual is None
    assert "vstack=inputs=2" in flt_dual
    assert "scale=1080:960:" in flt_dual

    # 3. No cam_box and detect_facecam_regions returns None -> blur_fallback
    monkeypatch.setattr(reframe_mod, "detect_facecam_regions", lambda *_a, **_kw: (None, []))
    flt_fb, variant_fb, used_fb = build_smart_split_filter(
        src_mp4, 0.0, 0.6, cam_box=None, blur_radius=28, blur_brightness=-0.20
    )
    assert variant_fb == "blur_fallback"
    assert used_fb is None
    assert "gblur=sigma=28" in flt_fb
    assert "eq=brightness=-0.200" in flt_fb

    # 4. No cam_box and detect_facecam_regions finds corner cam -> split_cam (with game_track_filter)
    detected = (24, 500, 280, 200)
    monkeypatch.setattr(reframe_mod, "detect_facecam_regions", lambda *_a, **_kw: (detected, [detected]))
    flt_det, variant_det, used_det = build_smart_split_filter(
        src_mp4, 0.0, 0.6, cam_box=None, game_track_filter=track_chain
    )
    assert variant_det == "split_cam"
    assert used_det == detected
    assert "crop=280:200:24:500" in flt_det
    assert f"[game]{track_chain}[game2];" in flt_det


def test_write_ass_captions_split_variant_divider_placement(tmp_path: Path) -> None:
    ren_cfg = RenderConfig(width=1080, height=1920)
    words = [WordTiming(start=0.2, end=0.8, word="insane", prob=0.99)]

    split_ass = write_ass_captions(
        words=words,
        clip_start=0.0,
        clip_end=5.0,
        ass_path=tmp_path / "split_cam.ass",
        hook_text="BIG PLAY",
        render_config=ren_cfg,
        mode="split_cam",
    )
    split_text = split_ass.read_text(encoding="utf-8")
    assert ",5,80,80,0,1" in split_text
    assert r"\pos(540,672)" in split_text

    dual_ass = write_ass_captions(
        words=words,
        clip_start=0.0,
        clip_end=5.0,
        ass_path=tmp_path / "dual_fallback.ass",
        hook_text="BIG PLAY",
        render_config=ren_cfg,
        mode="dual_fallback",
    )
    dual_text = dual_ass.read_text(encoding="utf-8")
    assert ",5,80,80,0,1" in dual_text
    assert r"\pos(540,960)" in dual_text


def test_render_one_clip_split_and_dual_alias_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_video = tmp_path / "source.mp4"
    src_video.write_bytes(b"00")
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    fake_meta = VideoMeta(width=1920, height=1080, fps=30.0, duration=30.0)
    monkeypatch.setattr(pipeline_mod, "probe_video", lambda _p: fake_meta)
    monkeypatch.setattr(reframe_mod, "probe_video", lambda _p: fake_meta)
    monkeypatch.setattr(pipeline_mod, "detect_facecam_regions", lambda *_a, **_kw: (None, []))
    monkeypatch.setattr(reframe_mod, "detect_facecam_regions", lambda *_a, **_kw: (None, []))
    monkeypatch.setattr(
        reframe_mod,
        "detect_dual_cam_regions",
        lambda *_a, **_kw: ((0, 0, 960, 1080), (962, 0, 958, 1080)),
    )
    captured_filters: dict[str, str] = {}

    def _fake_render(**kw: Any) -> None:
        captured_filters[Path(kw["output_path"]).stem] = str(kw["layout_filter"])
        Path(kw["output_path"]).write_bytes(b"fake-mp4")

    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _fake_render)

    cfg = Config(
        captions=CaptionsConfig(enabled=True),
        queue=QueueConfig(cleanup_temp=False),
        root_dir=tmp_path,
    )

    # 1. split without facecam falls back to blur (first fallback)
    split_mp4 = out_dir / "clip_split_fb.mp4"
    res_split = pipeline_mod._render_one_clip(
        video_path=src_video,
        clip_start=0.0,
        clip_end=8.0,
        out_mp4=split_mp4,
        work_dir=work_dir,
        config=cfg,
        mode="split",
        hook="WAIT FOR IT",
        bg_music=False,
        words=[WordTiming(0.5, 1.1, "wait", 0.99)],
    )
    assert res_split["mode"] == "blur"
    assert res_split.get("split_variant") is None
    assert res_split["cam_box"] is None
    assert "gblur=sigma=" in captured_filters["clip_split_fb"]

    split_meta = json.loads(Path(res_split["meta"]).read_text(encoding="utf-8"))
    assert split_meta["mode"] == "blur"
    assert "split_variant" not in split_meta
    assert split_meta["cam_box"] is None
    assert r"\pos(540,960)" not in (work_dir / "clip_split_fb.ass").read_text(encoding="utf-8")

    # 2. Explicit dual keeps 50/50 dual_fallback
    dual_mp4 = out_dir / "clip_dual_alias.mp4"
    res_dual = pipeline_mod._render_one_clip(
        video_path=src_video,
        clip_start=0.0,
        clip_end=8.0,
        out_mp4=dual_mp4,
        work_dir=work_dir,
        config=cfg,
        mode="dual",
        hook="WAIT FOR IT",
        bg_music=False,
        words=[WordTiming(0.5, 1.1, "wait", 0.99)],
    )
    assert res_dual["mode"] == "split"
    assert res_dual["split_variant"] == "dual_fallback"
    assert res_dual["cam_box"] is None

    dual_meta = json.loads(Path(res_dual["meta"]).read_text(encoding="utf-8"))
    assert dual_meta["mode"] == "split"
    assert dual_meta["split_variant"] == "dual_fallback"
    assert dual_meta["cam_box"] is None

    ass_text = (work_dir / "clip_dual_alias.ass").read_text(encoding="utf-8")
    assert r"\pos(540,960)" in ass_text


@pytest.mark.parametrize("req_mode", ["greenscreen", "dynamic"])
def test_render_one_clip_greenscreen_and_dynamic_fallback_to_blur(
    req_mode: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    src_video = tmp_path / "source.mp4"
    src_video.write_bytes(b"00")
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    fake_meta = VideoMeta(width=1920, height=1080, fps=30.0, duration=30.0)
    monkeypatch.setattr(pipeline_mod, "probe_video", lambda _p: fake_meta)
    monkeypatch.setattr(pipeline_mod, "detect_facecam_regions", lambda *_a, **_kw: (None, []))

    def _fail_track(**_kw: Any) -> str:
        raise AssertionError("plan_track_sendcmd must not be called when falling back to blur")

    monkeypatch.setattr(pipeline_mod, "plan_track_sendcmd", _fail_track)

    captured: dict[str, Any] = {}

    def _fake_render(**kw: Any) -> None:
        captured.update(kw)
        Path(kw["output_path"]).write_bytes(b"fake-mp4")

    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _fake_render)

    cfg = Config(
        captions=CaptionsConfig(enabled=True),
        queue=QueueConfig(cleanup_temp=False),
        root_dir=tmp_path,
    )
    res = pipeline_mod._render_one_clip(
        video_path=src_video,
        clip_start=0.0,
        clip_end=8.0,
        out_mp4=out_dir / f"clip_{req_mode}_fb.mp4",
        work_dir=work_dir,
        config=cfg,
        mode=req_mode,
        hook="WAIT FOR IT",
        bg_music=False,
        words=[WordTiming(0.5, 1.1, "wait", 0.99)],
    )
    assert res["mode"] == "blur"
    assert res.get("split_variant") is None
    assert res["cam_box"] is None
    assert "gblur=sigma=" in captured["layout_filter"]
    meta_payload = json.loads(Path(res["meta"]).read_text(encoding="utf-8"))
    assert meta_payload["mode"] == "blur"
    assert meta_payload["cam_box"] is None


def test_detect_facecam_regions_tightened_thresholds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    src_w, src_h = 1920, 1080
    pipe_w, pipe_h = 640, 360
    n_frames = 10
    frame_bytes = pipe_w * pipe_h * 3

    class _FakeProc:
        def __init__(self) -> None:
            self.stdin = None
            self.stdout = io.BytesIO(bytes(frame_bytes * n_frames))
            self.stderr = io.BytesIO(b"")

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:  # noqa: ARG002
            return 0

    class _FakeTensor:
        def __init__(self, arr: np.ndarray) -> None:
            self._arr = arr

        def cpu(self) -> "_FakeTensor":
            return self

        def numpy(self) -> np.ndarray:
            return self._arr

    class _FakeBoxes:
        def __init__(self, xyxy: list[list[float]], confs: list[float]) -> None:
            self.xyxy = _FakeTensor(np.array(xyxy, dtype=np.float32))
            self.conf = _FakeTensor(np.array(confs, dtype=np.float32))

        def __len__(self) -> int:
            return len(self.conf._arr)

    class _FakeItem:
        def __init__(self, xyxy: list[list[float]], confs: list[float]) -> None:
            self.boxes = _FakeBoxes(xyxy, confs) if xyxy else None

    seen_confs: list[float] = []

    class _FakeYOLO:
        def __init__(self, per_frame: list[tuple[list[list[float]], list[float]]]) -> None:
            self._per_frame = per_frame

        def predict(self, frames: list[Any], **kwargs: Any) -> list[_FakeItem]:
            seen_confs.append(float(kwargs["conf"]))
            assert len(frames) == len(self._per_frame)
            return [_FakeItem(xyxy, confs) for xyxy, confs in self._per_frame]

    monkeypatch.setattr(reframe_mod.subprocess, "Popen", lambda *_a, **_kw: _FakeProc())
    monkeypatch.setattr(reframe_mod, "detect_torch_device", lambda: "cpu")

    dummy_video = tmp_path / "dummy.mp4"
    dummy_model = tmp_path / "yolo.pt"

    def _run(per_frame: list[tuple[list[list[float]], list[float]]]) -> tuple[Any, list[Any]]:
        return reframe_mod.detect_facecam_regions(
            dummy_video, 0.0, 10.0, src_w, src_h, dummy_model, model=_FakeYOLO(per_frame)
        )

    # 1. Stable high-confidence corner (BL, 8/10 frames) -> accepted; YOLO called with conf=0.40
    stable_bl = [([[10.0, 250.0, 130.0, 350.0]], [0.75]) if i < 8 else ([], []) for i in range(n_frames)]
    primary, all_cams = _run(stable_bl)
    assert seen_confs[-1] == pytest.approx(0.40)
    assert primary is not None
    assert len(all_cams) == 1

    # 2. Low presence (4/10 frames < 55% = 6) -> rejected
    low_pres = [([[10.0, 250.0, 130.0, 350.0]], [0.80]) if i < 4 else ([], []) for i in range(n_frames)]
    assert _run(low_pres) == (None, [])

    # 3. Low median confidence (0.44 < 0.48) -> rejected
    low_conf = [([[10.0, 250.0, 130.0, 350.0]], [0.44]) if i < 8 else ([], []) for i in range(n_frames)]
    assert _run(low_conf) == (None, [])

    # 4. Jittery corner (center x alternates by 56px -> std ~0.044 > 0.032) -> rejected
    jittery = [
        ([[4.0 if i % 2 == 0 else 60.0, 250.0, 124.0 if i % 2 == 0 else 180.0, 350.0]], [0.80])
        if i < 8
        else ([], [])
        for i in range(n_frames)
    ]
    assert _run(jittery) == (None, [])

    # 5. Middle-edge (ML) not hugging outer edge (x1/640 = 0.09 > 0.06) -> rejected
    mid_inset = [([[58.0, 130.0, 178.0, 230.0]], [0.80]) if i < 9 else ([], []) for i in range(n_frames)]
    assert _run(mid_inset) == (None, [])

    # 6. Middle-edge (ML) hugging edge but 6/10 frames (< 70% = 7) -> rejected
    mid_low_pres = [([[4.0, 130.0, 124.0, 230.0]], [0.80]) if i < 6 else ([], []) for i in range(n_frames)]
    assert _run(mid_low_pres) == (None, [])

    # 7. Middle-edge (ML) hugging edge with 8/10 frames (>= 70%) -> accepted
    mid_ok = [([[4.0, 130.0, 124.0, 230.0]], [0.80]) if i < 8 else ([], []) for i in range(n_frames)]
    mid_primary, _ = _run(mid_ok)
    assert mid_primary is not None


def test_render_clip_nvenc_dynamic_pip_fullscreen_single_pass_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cam_box = (20, 20, 160, 120)
    full_flt = build_fullscreen_cam_filter(cam_box, width=1080, height=1920)
    assert full_flt == (
        "crop=160:120:20:20,hqdn3d=1.2:0.9:2.5:2.0,"
        "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=1080:1920,cas=0.20,setsar=1"
    )

    # Synthetic 3s 1280x720 MP4: solid blue gameplay + solid red facecam box at (20,20,160,120) + audio
    src_mp4 = tmp_path / "dyn_src.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x102080:s=1280x720:r=30:d=3.0,drawbox=x=20:y=20:w=160:h=120:color=0xE01010:t=fill",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
    )

    pip_assets = render_pip_overlay_assets(cam_box=cam_box, work_dir=tmp_path, stem="dyn", target_height=220)
    ass_path = tmp_path / "dyn.ass"
    ren_cfg = RenderConfig(width=1080, height=1920, fps=30, encoder="libx264", fallback_encoder="libx264")
    write_ass_captions(
        words=[
            WordTiming(start=0.2, end=0.9, word="watch", prob=0.99),
            WordTiming(start=1.1, end=1.9, word="reaction", prob=0.99),
            WordTiming(start=2.1, end=2.8, word="back", prob=0.99),
        ],
        clip_start=0.0,
        clip_end=3.0,
        ass_path=ass_path,
        hook_text="DYNAMIC SWITCH",
        render_config=ren_cfg,
    )

    captured_cmds: list[list[str]] = []
    orig_popen = render_mod.subprocess.Popen

    def _spy_popen(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        captured_cmds.append(list(cmd))
        return orig_popen(cmd, *args, **kwargs)

    monkeypatch.setattr(render_mod.subprocess, "Popen", _spy_popen)

    out_mp4 = tmp_path / "out_dynamic.mp4"
    dynamic_segments = [
        {"start": 0.0, "end": 1.0, "mode": "pip"},
        {"start": 1.0, "end": 2.0, "mode": "fullscreen"},
        {"start": 2.0, "end": 3.0, "mode": "pip"},
    ]
    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=3.0,
        layout_filter=build_blur_stack_filter(),
        ass_path=ass_path,
        output_path=out_mp4,
        cutout_xy=("16", "H-h-120"),
        render_config=ren_cfg,
        captions_enabled=True,
        pip_assets=pip_assets,
        dynamic_segments=dynamic_segments,
        dynamic_cam_box=cam_box,
    )

    assert out_mp4.is_file()
    meta = probe_video(out_mp4)
    assert meta.width == 1080
    assert meta.height == 1920
    assert meta.duration >= 2.7
    assert has_audio_stream(out_mp4)

    render_cmds = [c for c in captured_cmds if c and c[0] == "ffmpeg" and "-filter_complex" in c]
    assert len(render_cmds) == 1
    fc = render_cmds[0][render_cmds[0].index("-filter_complex") + 1]
    assert "split=3[vmain][vcam][vdyn]" in fc
    assert "overlay=0:0:enable='between(t,1.000,2.000)'" in fc
    # Fullscreen cam overlay must occur BEFORE ASS caption/hook burn
    assert fc.index("overlay=0:0:enable='between(t,1.000,2.000)'") < fc.index("ass=")

    # Visual verification: center pixel (away from captions/hook) is blue during pip (0.5s, 2.5s) and red during fullscreen (1.5s)
    cap = cv2.VideoCapture(str(out_mp4))
    try:
        def _sample_bgr(sec: float) -> tuple[float, float, float]:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(sec * 30)))
            ok, frame = cap.read()
            assert ok and frame is not None
            patch = frame[850:950, 490:590]  # Center band away from hook and bottom captions
            b, g, r = patch.mean(axis=(0, 1))
            return float(b), float(g), float(r)

        b0, _g0, r0 = _sample_bgr(0.5)
        b1, _g1, r1 = _sample_bgr(1.5)
        b2, _g2, r2 = _sample_bgr(2.5)
        assert b0 > r0 + 40.0  # Blue gameplay center at t=0.5s
        assert r1 > b1 + 80.0  # Red fullscreen facecam at t=1.5s
        assert b2 > r2 + 40.0  # Back to blue gameplay center at t=2.5s
    finally:
        cap.release()
