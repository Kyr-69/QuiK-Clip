"""Tests for v3.1 static streamer logo detection, logo-safe framing, and ASR/logo config & CLI wiring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

import dropzone_clipper.pipeline as pipeline_mod
from dropzone_clipper import build_cli_overrides, build_parser
from dropzone_clipper.config import Config, QueueConfig, apply_overrides, config_to_dict, load_config
from dropzone_clipper.reframe import apply_logo_safe_crop_x, detect_static_logo_box
from dropzone_clipper.signals import VideoMeta


def test_apply_logo_safe_crop_x_includes_kush3596_bottom_center_logo() -> None:
    """Exact kush_3596 geometry: pulls crop_x left to keep [YT] ISHOWSPEED 100% inside alongside subject."""
    src_w = 1920
    target_w = 608
    logo = (835, 1020, 250, 55)
    subject_x = 1270.0
    raw_crop_x = subject_x - target_w * 0.5  # 966.0 -> slices [835, 1085]

    safe_x = apply_logo_safe_crop_x(raw_crop_x, subject_x, target_w, src_w, logo, pad=18)

    lx, _ly, lw, _lh = logo
    assert safe_x <= lx
    assert safe_x + target_w >= lx + lw
    assert safe_x <= subject_x <= safe_x + target_w
    # Subject retains >= 6% breathing room from frame edges
    assert (subject_x - safe_x) >= target_w * 0.06
    assert (safe_x + target_w - subject_x) >= target_w * 0.06


def test_apply_logo_safe_crop_x_excludes_logo_when_subject_far_away() -> None:
    """When including logo would push subject out of frame, clamp cleanly outside without half-slicing."""
    src_w = 1920
    target_w = 608
    logo = (835, 1020, 250, 55)
    pad = 18
    logo_left = logo[0] - pad
    logo_right = logo[0] + logo[2] + pad

    # Far-right subject with a slicing crop_x -> pushed cleanly to the right of padded logo
    safe_right = apply_logo_safe_crop_x(1050.0, 1750.0, target_w, src_w, logo, pad=pad)
    assert safe_right >= logo_right
    assert safe_right <= src_w - target_w

    # Far-left subject with a slicing crop_x -> pushed cleanly to the left of padded logo
    safe_left = apply_logo_safe_crop_x(300.0, 180.0, target_w, src_w, logo, pad=pad)
    assert safe_left + target_w <= logo_left
    assert safe_left >= 0.0


def test_apply_logo_safe_crop_x_untouched_when_already_inside_or_outside() -> None:
    """Crop is left untouched when logo is already fully contained, fully outside, or absent."""
    src_w = 1920
    target_w = 608
    logo = (835, 1020, 250, 55)

    # Already fully containing padded logo [817, 1103] inside [660, 1268]
    assert apply_logo_safe_crop_x(660.0, 964.0, target_w, src_w, logo, pad=18) == pytest.approx(660.0)
    # Already completely right of padded logo
    assert apply_logo_safe_crop_x(1200.0, 1504.0, target_w, src_w, logo, pad=18) == pytest.approx(1200.0)
    # Already completely left of padded logo
    assert apply_logo_safe_crop_x(100.0, 404.0, target_w, src_w, logo, pad=18) == pytest.approx(100.0)
    # No logo box -> clamped passthrough
    assert apply_logo_safe_crop_x(966.0, 1270.0, target_w, src_w, None) == pytest.approx(966.0)


def _write_synthetic_video(path: Path, *, with_logo: bool, width: int = 1280, height: int = 720, n_frames: int = 12) -> None:
    """Create a short synthetic video with moving background and optional static icon+wordmark badge."""
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, 12.0, (width, height))
    assert writer.isOpened(), f"failed to open VideoWriter for {path}"
    rng = np.random.default_rng(42)
    try:
        for i in range(n_frames):
            # Dynamic textured background so non-logo pixels have high temporal std
            bg = rng.integers(30, 225, size=(height // 8, width // 8, 3), dtype=np.uint8)
            frame = cv2.resize(bg, (width, height), interpolation=cv2.INTER_NEAREST)
            # Moving colored bars across the frame
            shift = (i * 97) % width
            cv2.rectangle(frame, (shift, 0), (min(width - 1, shift + 120), height - 1), (20, 180, 60), -1)

            if with_logo:
                # Static bottom-center icon + wordmark: red badge + white text with dark outline
                icon_x, icon_y = 540, 668
                cv2.rectangle(frame, (icon_x, icon_y), (icon_x + 36, icon_y + 28), (20, 20, 235), -1)
                cv2.rectangle(frame, (icon_x, icon_y), (icon_x + 36, icon_y + 28), (10, 10, 10), 2)
                text_org = (icon_x + 48, icon_y + 25)
                cv2.putText(frame, "STREAMER", text_org, cv2.FONT_HERSHEY_SIMPLEX, 0.95, (0, 0, 0), 5, cv2.LINE_AA)
                cv2.putText(frame, "STREAMER", text_org, cv2.FONT_HERSHEY_SIMPLEX, 0.95, (255, 255, 255), 2, cv2.LINE_AA)

            writer.write(frame)
    finally:
        writer.release()


def test_detect_static_logo_box_synthetic_video(tmp_path: Path) -> None:
    """Detects and merges static icon+wordmark badge on moving background, and returns None when absent."""
    vid_with_logo = tmp_path / "with_logo.mp4"
    _write_synthetic_video(vid_with_logo, with_logo=True)

    box = detect_static_logo_box(vid_with_logo, start=0.0, duration=1.0)
    assert box is not None
    lx, ly, lw, lh = box
    # Should cover both the red icon (x=540..576) and the wordmark (x=588..~745) at bottom (y~668..696)
    assert 520 <= lx <= 550
    assert lx + lw >= 720
    assert 650 <= ly <= 675
    assert 22 <= lh <= 80

    # Masking the logo via exclude_boxes suppresses detection
    masked = detect_static_logo_box(vid_with_logo, start=0.0, duration=1.0, exclude_boxes=[(520, 650, 260, 60)])
    assert masked is None

    # Moving video without any static overlay returns None
    vid_no_logo = tmp_path / "no_logo.mp4"
    _write_synthetic_video(vid_no_logo, with_logo=False)
    assert detect_static_logo_box(vid_no_logo, start=0.0, duration=1.0) is None


def test_detect_static_logo_box_live_kush3596() -> None:
    """Live verification on kush_3596.mp4 ([YT] ISHOWSPEED bottom-center badge) when sample exists."""
    sample = Path("/mnt/storage/QuiK clip/CLIPPING/work/kush_3596.mp4")
    if not sample.is_file():
        pytest.skip("kush_3596.mp4 sample not present")

    box = detect_static_logo_box(sample, start=0.0, duration=30.0)
    assert box is not None
    lx, ly, lw, lh = box
    # Expected around x=43%-57% (825..1095), y=94%-99% (1015..1080) of 1920x1080
    assert 800 <= lx <= 860
    assert 1050 <= lx + lw <= 1120
    assert 1005 <= ly <= 1045
    assert 30 <= lh <= 75


def test_v31_config_and_cli_overrides(tmp_path: Path) -> None:
    """Config defaults, JSON round-trip, and CLI overrides for hotwords/ocr_vocab/logo_protect/logo_box."""
    cfg = Config()
    assert cfg.asr.hotwords == ()
    assert cfg.asr.ocr_vocab is True
    assert cfg.asr.preprocess_speech is False
    assert cfg.reframe.logo_protect is True

    # JSON round-trip with list hotwords
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({
            "asr": {
                "hotwords": ["IShowFlip", "IShowSpeed"],
                "ocr_vocab": False,
                "preprocess_speech": True,
            },
            "reframe": {"logo_protect": False},
        }),
        encoding="utf-8",
    )
    loaded = load_config(cfg_file, root_dir=tmp_path)
    assert loaded.asr.hotwords == ("IShowFlip", "IShowSpeed")
    assert loaded.asr.ocr_vocab is False
    assert loaded.asr.preprocess_speech is True
    assert loaded.reframe.logo_protect is False

    as_dict = config_to_dict(loaded)
    assert as_dict["asr"]["hotwords"] == ["IShowFlip", "IShowSpeed"]
    assert as_dict["asr"]["ocr_vocab"] is False
    assert as_dict["asr"]["preprocess_speech"] is True
    assert as_dict["reframe"]["logo_protect"] is False

    # apply_overrides accepts tuple or list for hotwords
    ov_cfg = apply_overrides(cfg, {"asr": {"hotwords": ("Luffy", "Zoro"), "ocr_vocab": False}, "reframe": {"logo_protect": False}})
    assert ov_cfg.asr.hotwords == ("Luffy", "Zoro")
    assert ov_cfg.asr.ocr_vocab is False
    assert ov_cfg.reframe.logo_protect is False

    # CLI flags on run & detect
    parser = build_parser()
    base_run = parser.parse_args(["run", "video.mp4"])
    assert build_cli_overrides(base_run) == {}
    assert base_run.logo_box == ""

    args_run = parser.parse_args([
        "run",
        "video.mp4",
        "--hotwords",
        "IShowFlip, IShowSpeed",
        "--no-ocr-vocab",
        "--no-logo-protect",
        "--logo-box",
        "835,1020,250,55",
    ])
    assert args_run.logo_box == "835,1020,250,55"
    assert build_cli_overrides(args_run) == {
        "asr": {"hotwords": ["IShowFlip", "IShowSpeed"], "ocr_vocab": False},
        "reframe": {"logo_protect": False},
    }

    args_det = parser.parse_args(["detect", "video.mp4", "--hotwords", "IShowFlip", "--no-ocr-vocab"])
    assert build_cli_overrides(args_det) == {
        "asr": {"hotwords": ["IShowFlip"], "ocr_vocab": False},
    }


def test_pipeline_forwards_logo_box_and_validates_invalid_logo_box(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_pipeline validates --logo-box and _render_one_clip forwards logo_box & logo_protect to plan_track_sendcmd."""
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"00")
    cfg = Config(queue=QueueConfig(cleanup_temp=True), root_dir=tmp_path)

    bad = pipeline_mod.run_pipeline(str(vid), cfg, logo_box="bad,box,1,2")
    assert "error" in bad and "logo_box" in bad["error"]

    captured_plan: dict[str, Any] = {}

    def _fake_plan(**kw: Any) -> str:
        captured_plan.update(kw)
        return "scale=1080:1920"

    monkeypatch.setattr(pipeline_mod, "probe_video", lambda _p: VideoMeta(1920, 1080, 30.0, 20.0))
    monkeypatch.setattr(pipeline_mod, "detect_facecam_regions", lambda **_kw: (None, []))
    monkeypatch.setattr(pipeline_mod, "plan_track_sendcmd", _fake_plan)
    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", lambda **_kw: None)
    monkeypatch.setattr(pipeline_mod, "write_clip_metadata", lambda **kw: tmp_path / "m.json")

    cfg_no_protect = apply_overrides(cfg, {"reframe": {"logo_protect": False}})
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    pipeline_mod._render_one_clip(
        video_path=vid,
        clip_start=0.0,
        clip_end=10.0,
        out_mp4=tmp_path / "out.mp4",
        work_dir=work,
        config=cfg_no_protect,
        mode="track",
        bg_music=False,
        logo_box_tuple=(835, 1020, 250, 55),
    )
    assert captured_plan["logo_box"] == (835, 1020, 250, 55)
    assert captured_plan["logo_protect"] is False
