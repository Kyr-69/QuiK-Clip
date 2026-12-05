"""Focused regression tests for v3.0.0 hardware, reframing, rendering, and publish-kit fixes."""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import cv2
import pytest

import dropzone_clipper.hw as hw_mod
import dropzone_clipper.render as render_mod
from dropzone_clipper.config import CaptionsConfig, RenderConfig
from dropzone_clipper.publish_kit import build_publish_kit, write_cmx3600_edl, write_fcpxml
from dropzone_clipper.reframe import (
    _box_overlaps_excluded,
    build_blur_stack_filter,
    build_split_stack_filter,
    render_pip_overlay_assets,
)
from dropzone_clipper.render import (
    CAPTION_PRESETS,
    _fmt_ass_time,
    _group_caption_chunks,
    _wrap_hook_text,
    render_clip_nvenc,
    resolve_caption_config,
    write_ass_captions,
)
from dropzone_clipper.signals import WordTiming, has_audio_stream, probe_video


def test_fmt_ass_time_no_60_overflow_and_ass_escaping(tmp_path: Path) -> None:
    assert _fmt_ass_time(59.996) == "0:01:00.00"
    assert _fmt_ass_time(3599.996) == "1:00:00.00"
    assert _fmt_ass_time(-2.5) == "0:00:00.00"
    assert _fmt_ass_time(0.0) == "0:00:00.00"

    wrapped = _wrap_hook_text("WAIT\\NFOR\nTHIS\r{INJECTED}", max_line_chars=18)
    assert "\n" not in wrapped
    assert "\r" not in wrapped
    assert "{" not in wrapped and "}" not in wrapped
    # Only the intentional balanced line-wrap \N may appear, never user-supplied backslashes
    assert wrapped.replace("\\N", "").count("\\") == 0

    ass_path = tmp_path / "escape.ass"
    words = [
        # Zero-centisecond event (rounded start == rounded end -> skipped)
        WordTiming(start=0.100, end=0.104, word="tiny", prob=0.99),
        WordTiming(start=0.200, end=0.600, word="bad\\word\nhere{x}", prob=0.99),
    ]
    write_ass_captions(
        words=words,
        clip_start=0.0,
        clip_end=1.0,
        ass_path=ass_path,
        hook_text="HOOK\\TEST\nLINE{1}",
    )
    text = ass_path.read_text(encoding="utf-8")
    word_lines = [ln for ln in text.splitlines() if ln.startswith("Dialogue: 0,") and ",WordPop," in ln]
    assert len(word_lines) == 1
    assert "TINY" not in word_lines[0]
    assert "BADWORD HERE" in word_lines[0]
    # No raw control chars or stray backslashes leaked into the spoken text payload
    payload = word_lines[0].split(",,", 1)[1]
    assert "\r" not in payload
    assert "BADWORD HEREX" in payload


def test_resolve_caption_config_wordpop_preset_split_hook_and_char_budget(tmp_path: Path) -> None:
    hormozi_cfg = resolve_caption_config(CaptionsConfig(), preset="hormozi")
    assert hormozi_cfg.preset == "hormozi"
    assert hormozi_cfg.font_size == CAPTION_PRESETS["hormozi"]["font_size"]

    # Explicitly switching back to wordpop applies CAPTION_PRESETS["wordpop"] instead of short-circuiting
    back_to_wordpop = resolve_caption_config(hormozi_cfg, preset="wordpop")
    assert back_to_wordpop.preset == "wordpop"
    assert back_to_wordpop.font_size == CAPTION_PRESETS["wordpop"]["font_size"]
    assert back_to_wordpop.primary_color == CAPTION_PRESETS["wordpop"]["primary_color"]
    assert back_to_wordpop.outline == CAPTION_PRESETS["wordpop"]["outline"]

    # Char-width budget splits 3 long uppercase words cleanly so they don't wrap wildly on \fscx112
    long_words = [
        WordTiming(0.0, 0.3, "UNBELIEVABLE", 0.99),
        WordTiming(0.3, 0.6, "CHAMPIONSHIP", 0.99),
        WordTiming(0.6, 0.9, "DOMINATION", 0.99),
    ]
    chunks = _group_caption_chunks(long_words, max_words=3, max_gap=0.6, max_chars=18)
    assert len(chunks) == 3

    # Split mode hook sits at round(height * 0.35) = 672 with pill & accent bar anchored to same \pos
    ass_split = tmp_path / "split.ass"
    write_ass_captions(
        words=[WordTiming(0.1, 0.5, "nice", 0.99)],
        clip_start=0.0,
        clip_end=2.0,
        ass_path=ass_split,
        hook_text="SPLIT TEST",
        render_config=RenderConfig(width=1080, height=1920),
        mode="split",
    )
    lines = ass_split.read_text(encoding="utf-8").splitlines()
    l1 = next(ln for ln in lines if ln.startswith("Dialogue: 1,"))
    l2 = next(ln for ln in lines if ln.startswith("Dialogue: 2,"))
    l3 = next(ln for ln in lines if ln.startswith("Dialogue: 3,"))
    assert r"\an7\pos(540,672)" in l1
    assert r"\an7\pos(540,672)" in l2
    assert r"\pos(540,672)" in l3


def test_split_and_blur_stack_filters_aspect_ratio_guards() -> None:
    split_f = build_split_stack_filter((0, 0, 320, 180), width=1080, height=1920)
    assert "scale=1080:1248:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1248" in split_f

    blur_f = build_blur_stack_filter(width=1080, height=1920)
    assert "scale=1076:1916:force_original_aspect_ratio=decrease:flags=lanczos" in blur_f


def test_render_pip_overlay_assets_and_single_pass_alphamerge_render(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cam_box = (16, 480, 320, 220)
    assets = render_pip_overlay_assets(cam_box=cam_box, work_dir=tmp_path, stem="clip01", target_height=220)

    expected_keys = {
        "alpha_png", "bezel_png", "cx", "cy", "cw", "ch",
        "out_w", "out_h", "canvas_w", "canvas_h", "pad_left", "pad_top",
    }
    assert set(assets.keys()) == expected_keys
    assert assets["alpha_png"].is_file()
    assert assets["bezel_png"].is_file()

    alpha_img = cv2.imread(str(assets["alpha_png"]), cv2.IMREAD_UNCHANGED)
    bezel_img = cv2.imread(str(assets["bezel_png"]), cv2.IMREAD_UNCHANGED)
    assert alpha_img is not None and alpha_img.ndim == 2
    assert bezel_img is not None and bezel_img.ndim == 3 and bezel_img.shape[2] == 4
    assert alpha_img.shape == (assets["canvas_h"], assets["canvas_w"])
    assert bezel_img.shape[:2] == (assets["canvas_h"], assets["canvas_w"])

    # Generate tiny synthetic video with audio and render end-to-end with single-pass pip_assets (has_bg=False)
    src_mp4 = tmp_path / "src.mp4"
    out_mp4 = tmp_path / "out_pip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=0.6:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
    )

    captured_cmds: list[list[str]] = []
    orig_popen = render_mod.subprocess.Popen

    def _spy_popen(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        captured_cmds.append(list(cmd))
        return orig_popen(cmd, *args, **kwargs)

    monkeypatch.setattr(render_mod.subprocess, "Popen", _spy_popen)

    ren_cfg = RenderConfig(
        width=1080,
        height=1920,
        fps=30,
        encoder="libx264",
        fallback_encoder="libx264",
        limiter_enabled=True,
        limiter_limit=0.92,
    )
    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=0.5,
        layout_filter=build_blur_stack_filter(),
        ass_path=None,
        output_path=out_mp4,
        cutout_xy=("16", "H-h-120"),
        render_config=ren_cfg,
        captions_enabled=False,
        pip_assets=assets,
    )

    assert out_mp4.is_file()
    meta = probe_video(out_mp4)
    assert meta.width == 1080 and meta.height == 1920
    assert has_audio_stream(out_mp4)

    render_cmds = [c for c in captured_cmds if c and c[0] == "ffmpeg" and "-filter_complex" in c]
    assert len(render_cmds) == 1
    cmd = render_cmds[0]
    fc_idx = cmd.index("-filter_complex")
    fc = cmd[fc_idx + 1]
    assert "setpts=PTS-STARTPTS,fps=30" in fc
    assert fc.index("setpts=PTS-STARTPTS,fps=30") < fc.index("gblur=")
    assert "alphamerge=shortest=1" in fc
    assert "alimiter=limit=0.920" in fc
    assert "aformat=sample_rates=48000:channel_layouts=stereo" in fc
    assert "linear=true" in fc
    assert "-colorspace" in cmd and "bt709" in cmd
    assert "-g" in cmd and "60" in cmd
    assert "-profile:v" in cmd and "high" in cmd


def test_write_cmx3600_edl_clip_relative_exact_frames_and_publish_kit(tmp_path: Path) -> None:
    edl_path = tmp_path / "clip.edl"
    # Fractional start/end that previously caused ±1 frame drift when rounded separately
    write_cmx3600_edl(
        edl_path=edl_path,
        title="Exact Clip",
        source_name="clip_01.mp4",
        start_sec=12.501,
        end_sec=15.501,
        fps=30,
    )
    text = edl_path.read_text(encoding="utf-8")
    assert "AA/V" in text
    assert "00:00:00:00 00:00:03:00 00:00:00:00 00:00:03:00" in text

    # Video-only clip emits V instead of AA/V
    edl_v = tmp_path / "video_only.edl"
    write_cmx3600_edl(
        edl_path=edl_v,
        title="Silent",
        source_name="silent.mp4",
        start_sec=5.0,
        end_sec=7.5,
        fps=30,
        has_audio=False,
    )
    v_text = edl_v.read_text(encoding="utf-8")
    assert "AA/V" not in v_text
    assert "001  AX       V     C        00:00:00:00 00:00:02:15 00:00:00:00 00:00:02:15" in v_text

    # Vertical FCPXML uses FFVideoFormatRateUndefined
    mp4 = tmp_path / "vert.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x223344:s=360x640:r=24:d=1.2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.2",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(mp4),
        ],
        check=True,
    )
    fcpxml_path = tmp_path / "vert.fcpxml"
    write_fcpxml(fcpxml_path, title="Vert", media_path=mp4, duration_sec=1.2, fps=24, width=360, height=640)
    root = ET.fromstring(fcpxml_path.read_text(encoding="utf-8"))
    fmt = root.find("./resources/format")
    assert fmt is not None and fmt.attrib["name"] == "FFVideoFormatRateUndefined"

    # build_publish_kit honors clip_entry hashtags and uses ZIP_STORED for .mp4/.jpg
    kit = build_publish_kit(
        {
            "clip": str(mp4),
            "start": 40.0,
            "end": 41.2,
            "hook": "CUSTOM TAGS",
            "hashtags": ["#custom1", "#custom2"],
        },
        default_hashtags=("#default1", "#default2"),
    )
    assert "#custom1 #custom2" in kit["post_text"]
    assert "#default1" not in kit["post_text"]
    edl_kit_txt = Path(kit["edl"]).read_text(encoding="utf-8")
    assert "00:00:00:00" in edl_kit_txt

    with zipfile.ZipFile(kit["kit_path"], "r") as zf:
        for info in zf.infolist():
            if info.filename.endswith((".mp4", ".jpg")):
                assert info.compress_type == zipfile.ZIP_STORED
            else:
                assert info.compress_type == zipfile.ZIP_DEFLATED


def test_cancel_check_skips_encoder_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src_mp4 = tmp_path / "dummy.mp4"
    src_mp4.write_bytes(b"00")
    out_mp4 = tmp_path / "out.mp4"

    monkeypatch.setattr(render_mod, "has_audio_stream", lambda _p: False)
    monkeypatch.setattr(render_mod, "_is_hdr_video", lambda _p: False)

    cancelled = False
    attempts: list[str] = []

    class _FakeProc:
        def __init__(self, cmd: list[str]) -> None:
            self.returncode = 1
            enc_idx = cmd.index("-c:v")
            attempts.append(cmd[enc_idx + 1])

        def communicate(self) -> tuple[str, str]:
            nonlocal cancelled
            cancelled = True
            return ("", "terminated")

    monkeypatch.setattr(render_mod.subprocess, "Popen", lambda cmd, **_kw: _FakeProc(cmd))

    ren_cfg = RenderConfig(encoder="h264_nvenc", fallback_encoder="libx264")
    with pytest.raises(subprocess.CalledProcessError):
        render_clip_nvenc(
            video_path=src_mp4,
            start=0.0,
            duration=2.0,
            layout_filter="scale=1080:1920",
            ass_path=None,
            output_path=out_mp4,
            render_config=ren_cfg,
            captions_enabled=False,
            cancel_check=lambda: cancelled,
        )

    assert attempts == ["h264_nvenc"]


def test_box_overlaps_excluded_keeps_outer_quarter_subjects_when_empty() -> None:
    src_w, src_h = 1920, 1080
    # Real subject standing in left 24% with ~8% frame area (previously falsely rejected at <14%)
    assert _box_overlaps_excluded(50.0, 200.0, 410.0, 660.0, [], src_w, src_h) is False
    # Tiny (<1.5%) corner-pinned HUD icon IS still rejected
    assert _box_overlaps_excluded(10.0, 10.0, 110.0, 110.0, [], src_w, src_h) is True
    # Explicit excluded cam box rejects overlapping detection
    assert _box_overlaps_excluded(60.0, 720.0, 280.0, 980.0, [(20, 700, 320, 340)], src_w, src_h) is True


def test_hw_immutable_encoders_chain_and_whisper_cuda_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    hw_mod.detect_available_encoders.cache_clear()
    encs = hw_mod.detect_available_encoders()
    assert isinstance(encs, tuple)
    assert "libx264" in encs

    # detect_encoder_chain filters out broken HW encoders and always terminates in libx264
    monkeypatch.setattr(hw_mod.sys, "platform", "linux")
    monkeypatch.setattr(hw_mod, "detect_available_encoders", lambda _bin="ffmpeg": ("h264_nvenc", "h264_qsv", "libx264"))
    monkeypatch.setattr(hw_mod, "_has_nvidia_gpu", lambda: True)
    monkeypatch.setattr(hw_mod, "_probe_encoder_works", lambda enc: enc == "h264_qsv")
    assert hw_mod.detect_encoder_chain("auto") == ["h264_qsv", "libx264"]
    assert hw_mod.detect_best_encoder("auto") == "h264_qsv"

    # resolve_whisper_device accepts cuda:* prefix and checks CTranslate2 CUDA availability
    monkeypatch.setattr(hw_mod, "_ctranslate2_cuda_available", lambda: True)
    assert hw_mod.resolve_whisper_device("cuda:0", "float16") == ("cuda", "float16")
    assert hw_mod.resolve_whisper_device("cpu", "float16") == ("cpu", "int8")
    monkeypatch.setattr(hw_mod, "_ctranslate2_cuda_available", lambda: False)
    assert hw_mod.resolve_whisper_device("cuda:1", "float16") == ("cpu", "int8")
