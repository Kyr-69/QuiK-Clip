import json
import subprocess
from pathlib import Path

from dropzone_clipper.config import (
    AmbientFallbackConfig,
    BgMusicConfig,
    CaptionsConfig,
    DuckingConfig,
    RenderConfig,
)
import numpy as np

from dropzone_clipper.reframe import (
    _smooth_track_trajectory,
    build_blur_stack_filter,
    build_dual_cam_filter,
    build_split_stack_filter,
    render_greenscreen_cutout,
)
from dropzone_clipper.render import (
    build_ass_header,
    lookup_music_credit,
    render_clip_nvenc,
    write_ass_captions,
    write_clip_metadata,
)
from dropzone_clipper.signals import WordTiming, has_audio_stream, probe_video


def test_render_with_auto_ducking_integration(tmp_path: Path) -> None:
    src_mp4 = tmp_path / "synthetic_vod.mp4"
    bg_wav = tmp_path / "music.wav"
    out_mp4 = tmp_path / "out_clip.mp4"

    # Generate 2.5s synthetic 1280x720 video with 440Hz tone
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2.5:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    # Generate 2.5s synthetic 220Hz background music
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=2.5",
            str(bg_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    bg_cfg = BgMusicConfig(
        enabled=True,
        track_dir=str(tmp_path),
        selection="first",
        base_volume=0.16,
        ducking=DuckingConfig(enabled=True, threshold=0.03, ratio=8.0, attack_ms=50, release_ms=400),
        fade_in_sec=0.3,
        fade_out_sec=0.3,
    )
    ren_cfg = RenderConfig(width=1080, height=1920, fps=30, encoder="libx264", fallback_encoder="libx264")

    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=2.0,
        layout_filter=build_blur_stack_filter(),
        ass_path=None,
        output_path=out_mp4,
        fps=30,
        bg_music_config=bg_cfg,
        render_config=ren_cfg,
        bg_music_path=bg_wav,
    )
    meta_path = write_clip_metadata(out_mp4, start=0.0, end=2.0, score=0.95, hook="TEST HOOK")

    assert out_mp4.exists()
    meta = probe_video(out_mp4)
    assert meta.width == 1080
    assert meta.height == 1920
    assert meta.duration >= 1.5
    assert has_audio_stream(out_mp4)
    meta_json = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta_json["hook"] == "TEST HOOK"


def test_lookup_music_credit_keyword_priority_over_subdir() -> None:
    music_dir = Path(__file__).resolve().parents[1] / "assets" / "music"
    credit = lookup_music_credit(music_dir / "cozy_lofi" / "biscuit.mp3", music_dir)
    assert credit is not None
    assert "Lukrembo" in credit
    assert "StreamBeats" not in credit


def test_render_with_empty_music_dir_ambient_fallback_and_custom_captions(tmp_path: Path) -> None:
    src_mp4 = tmp_path / "vod.mp4"
    empty_music = tmp_path / "empty_music"
    empty_music.mkdir()
    ass_path = tmp_path / "subs.ass"
    out_mp4 = tmp_path / "out_ambient.mp4"

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=2.0:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    cap_cfg = CaptionsConfig(font="Arial", font_size=64, uppercase=False, max_words=2)
    ren_cfg = RenderConfig(
        width=720,
        height=1280,
        fps=30,
        encoder="libx264",
        fallback_encoder="libx264",
        limiter_enabled=True,
        limiter_limit=0.90,
    )
    write_ass_captions(
        words=[WordTiming(start=0.1, end=0.8, word="hello", prob=0.99), WordTiming(start=0.85, end=1.4, word="world", prob=0.99)],
        clip_start=0.0,
        clip_end=1.8,
        ass_path=ass_path,
        hook_text="HOOK",
        captions_config=cap_cfg,
        render_config=ren_cfg,
    )
    ass_text = ass_path.read_text(encoding="utf-8")
    assert "PlayResX: 720" in ass_text
    assert "Style: WordPop,Arial,64," in ass_text
    assert "hello" in ass_text

    bg_cfg = BgMusicConfig(
        enabled=True,
        track_dir=str(empty_music),
        preset="ambient_brown",
        ambient_fallback=AmbientFallbackConfig(enabled=True, type="brown", volume=0.035, lowpass_hz=450),
        fade_in_sec=0.2,
        fade_out_sec=0.2,
    )
    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=1.8,
        layout_filter=build_blur_stack_filter(width=720, height=1280),
        ass_path=ass_path,
        output_path=out_mp4,
        fps=30,
        bg_music_config=bg_cfg,
        render_config=ren_cfg,
    )
    assert out_mp4.exists()
    meta = probe_video(out_mp4)
    assert meta.width == 720
    assert meta.height == 1280
    assert has_audio_stream(out_mp4)


def test_smooth_track_trajectory_deadzone_pan_and_scene_cut() -> None:
    fps = 20
    # Scene 1 (0..2s): tiny jitter around 200 -> should stay locked inside deadzone
    jitter = 200.0 + np.array([(-1) ** i * 12.0 for i in range(40)], dtype=np.float64)
    # Still Scene 1 (2..4s): smooth pan to 650
    pan = np.full(40, 650.0, dtype=np.float64)
    # Scene 2 (4..5s): hard scene cut at 4.0s to x=100
    scene2 = np.full(20, 100.0, dtype=np.float64)
    targets = np.concatenate([jitter, pan, scene2])

    kfs = _smooth_track_trajectory(
        targets=targets,
        cut_times=[4.0],
        sample_fps=fps,
        min_x=0.0,
        max_x=800.0,
    )
    # Initial keyframe at 0.0 and no jitter keyframes during first 1.5s
    early = [x for t, x in kfs if t < 1.5]
    assert len(early) == 1
    assert abs(early[0] - 200.0) <= 15.0

    # Within-scene pan produces multiple smooth intermediate steps without overshoot
    pan_kfs = [(t, x) for t, x in kfs if 1.9 <= t < 4.0]
    assert len(pan_kfs) >= 8
    xs_pan = [x for _, x in pan_kfs]
    assert max(xs_pan) <= 651.0
    assert xs_pan[-1] > 600.0
    # No single within-scene step exceeds velocity clamp (900px/s / 20Hz = 45px) + tiny eps
    for (_, x0), (_, x1) in zip(pan_kfs, pan_kfs[1:]):
        assert abs(x1 - x0) <= 45.5

    # Instantaneous reset at scene cut t=4.0
    cut_kfs = [x for t, x in kfs if abs(t - 4.0) < 1e-6]
    assert len(cut_kfs) == 1
    assert abs(cut_kfs[0] - 100.0) < 1.0


def test_template_filters_render_cleanly(tmp_path: Path) -> None:
    blur_f = build_blur_stack_filter()
    assert "gblur=sigma=36" in blur_f
    assert "eq=brightness=-0.160" in blur_f
    assert "flags=lanczos" in blur_f
    assert "0x1E1E24" in blur_f

    split_f = build_split_stack_filter((0, 0, 320, 180))
    assert split_f.count("flags=lanczos") == 2
    assert "(ih-672)/2" in split_f
    assert "0x0B0B0D" in split_f
    assert "cas=strength=" in split_f

    dual_f = build_dual_cam_filter((0, 0, 640, 720), (640, 0, 640, 720))
    assert dual_f.count("flags=lanczos") == 2
    assert "0x0B0B0D" in dual_f

    src_mp4 = tmp_path / "src.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=0.5:size=1280x720:rate=30",
            "-c:v", "libx264", "-preset", "ultrafast",
            str(src_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    ren_cfg = RenderConfig(width=1080, height=1920, fps=30, encoder="libx264", fallback_encoder="libx264")
    for name, filt in [("split", split_f), ("dual", dual_f)]:
        out_mp4 = tmp_path / f"{name}.mp4"
        render_clip_nvenc(
            video_path=src_mp4,
            start=0.0,
            duration=0.4,
            layout_filter=filt,
            ass_path=None,
            output_path=out_mp4,
            fps=30,
            render_config=ren_cfg,
            captions_enabled=False,
        )
        meta = probe_video(out_mp4)
        assert meta.width == 1080
        assert meta.height == 1920


def test_hook_ass_styling_mode_placement_and_animation(tmp_path: Path) -> None:
    expected_hook_bg = (
        "Style: HookBg,Fira Sans,58,&H24100C0B,&H24100C0B,&H40342C2A,&H00000000,"
        "0,0,0,0,100,100,0,0,1,2,0,7,0,0,0,1"
    )
    for top_mode in ("greenscreen", "track", "blur"):
        hdr = build_ass_header(CaptionsConfig(), RenderConfig(), mode=top_mode)
        assert (
            "Style: Hook,Fira Sans,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H70000000,"
            "-1,0,0,0,100,100,1,0,1,3,2,8,80,80,210,1"
        ) in hdr
        assert expected_hook_bg in hdr

    for divider_mode in ("split", "dual"):
        hdr = build_ass_header(CaptionsConfig(), RenderConfig(), mode=divider_mode)
        assert (
            "Style: Hook,Fira Sans,58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H70000000,"
            "-1,0,0,0,100,100,1,0,1,3,2,5,80,80,0,1"
        ) in hdr
        assert expected_hook_bg in hdr

    pop_fx = r"\fad(100,220)\fscx86\fscy86\t(0,110,\fscx104\fscy104)\t(110,190,\fscx100\fscy100)"

    ass_long = tmp_path / "hook_long.ass"
    write_ass_captions(
        words=[WordTiming(start=0.2, end=0.8, word="hello", prob=0.98)],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=ass_long,
        hook_text="YOU WANT XBOX OR PLAYSTATION",
        mode="dual",
    )
    long_lines = ass_long.read_text(encoding="utf-8").splitlines()
    layer1_long = [ln for ln in long_lines if ln.startswith("Dialogue: 1,") and ",HookBg," in ln]
    layer2_long = [ln for ln in long_lines if ln.startswith("Dialogue: 2,") and ",HookBg," in ln]
    layer3_long = [ln for ln in long_lines if ln.startswith("Dialogue: 3,") and ",Hook," in ln]
    assert len(layer1_long) == 1
    assert len(layer2_long) == 1
    assert len(layer3_long) == 1
    assert r"\p1}" in layer1_long[0] and pop_fx in layer1_long[0]
    assert r"\1c&H003300FF&" in layer2_long[0] and r"\p1}" in layer2_long[0] and pop_fx in layer2_long[0]
    assert pop_fx in layer3_long[0]
    assert r"YOU WANT XBOX\N{\1c&H0026E0FF&}OR PLAYSTATION" in layer3_long[0]

    ass_short = tmp_path / "hook_short.ass"
    write_ass_captions(
        words=[WordTiming(start=0.2, end=0.8, word="hello", prob=0.98)],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=ass_short,
        hook_text="I'M BACK AGAIN",
        mode="blur",
    )
    short_txt = ass_short.read_text(encoding="utf-8")
    short_lines = short_txt.splitlines()
    layer1_short = [ln for ln in short_lines if ln.startswith("Dialogue: 1,") and ",HookBg," in ln]
    layer2_short = [ln for ln in short_lines if ln.startswith("Dialogue: 2,") and ",HookBg," in ln]
    layer3_short = [ln for ln in short_lines if ln.startswith("Dialogue: 3,") and ",Hook," in ln]
    assert len(layer1_short) == 1 and r"\p1}" in layer1_short[0]
    assert len(layer2_short) == 1 and r"\1c&H003300FF&" in layer2_short[0]
    assert len(layer3_short) == 1 and pop_fx in layer3_short[0] and "I'M BACK AGAIN" in layer3_short[0]
    assert r"\1c&H0026E0FF&" not in short_txt


def test_smooth_track_trajectory_output_fps_upsampling_and_accel_clamp() -> None:
    sample_fps = 20
    output_fps = 60
    # Scene 1 (0..3.0s): hold at 120 for 0.5s, then pan smoothly to 720
    # Scene 2 (3.0..4.0s): hard scene cut to 180
    targets = np.concatenate([
        np.full(10, 120.0, dtype=np.float64),
        np.full(50, 720.0, dtype=np.float64),
        np.full(20, 180.0, dtype=np.float64),
    ])

    kfs_20 = _smooth_track_trajectory(
        targets=targets,
        cut_times=[3.0],
        sample_fps=sample_fps,
        min_x=0.0,
        max_x=800.0,
        output_fps=20,
    )
    kfs_60 = _smooth_track_trajectory(
        targets=targets,
        cut_times=[3.0],
        sample_fps=sample_fps,
        min_x=0.0,
        max_x=800.0,
        output_fps=output_fps,
    )

    pan_20 = [(t, x) for t, x in kfs_20 if 0.0 < t < 3.0]
    pan_60 = [(t, x) for t, x in kfs_60 if 0.0 < t < 3.0]
    assert len(pan_60) > len(pan_20)

    xs_60 = [x for _, x in pan_60]
    assert max(xs_60) <= 720.5  # zero overshoot
    assert min(xs_60) >= 119.5
    assert xs_60[-1] > 690.0

    # Smooth 60Hz per-frame velocity clamp (480 px/s / 60Hz + 1px margin)
    for (_, x0), (_, x1) in zip(pan_60, pan_60[1:]):
        assert abs(x1 - x0) <= (480.0 / output_fps) + 1.0

    # Instant scene-cut reset at t=3.0
    cut_kfs = [x for t, x in kfs_60 if abs(t - 3.0) < 1e-6]
    assert len(cut_kfs) == 1
    assert abs(cut_kfs[0] - 180.0) < 1.0


def test_render_greenscreen_cutout_studio_bezel_and_hook_render(tmp_path: Path) -> None:
    src_mp4 = tmp_path / "gs_src.mp4"
    cutout_mkv = tmp_path / "cutout.mkv"
    ass_path = tmp_path / "hook.ass"
    out_mp4 = tmp_path / "gs_composite.mp4"

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=duration=0.5:size=1280x720:rate=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    cam_box = (20, 480, 320, 220)
    target_height = 220
    expected_out_w = max(64, round(cam_box[2] * (target_height / float(cam_box[3]))) & ~1)
    expected_out_h = target_height & ~1

    render_greenscreen_cutout(
        video_path=src_mp4,
        start=0.0,
        duration=0.5,
        cam_box=cam_box,
        seg_model_path=tmp_path / "unused_seg.pt",
        output_mkv=cutout_mkv,
        fps=30,
        target_height=target_height,
    )
    assert cutout_mkv.exists()

    cutout_meta = probe_video(cutout_mkv)
    assert cutout_meta.width == expected_out_w + 40
    assert cutout_meta.height == expected_out_h + 50

    stream_probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,pix_fmt",
                "-of", "json", str(cutout_mkv),
            ],
            text=True,
        )
    )
    assert stream_probe["streams"][0]["codec_name"] == "ffv1"
    assert stream_probe["streams"][0]["pix_fmt"] == "bgra"

    ren_cfg = RenderConfig(width=1080, height=1920, fps=30, encoder="libx264", fallback_encoder="libx264")
    write_ass_captions(
        words=[WordTiming(start=0.05, end=0.45, word="clutch", prob=0.99)],
        clip_start=0.0,
        clip_end=0.5,
        ass_path=ass_path,
        hook_text="WAIT FOR THIS INSANE CLUTCH",
        render_config=ren_cfg,
        mode="greenscreen",
    )

    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=0.5,
        layout_filter=build_blur_stack_filter(),
        ass_path=ass_path,
        output_path=out_mp4,
        fps=30,
        cutout_path=cutout_mkv,
        render_config=ren_cfg,
    )
    assert out_mp4.exists()
    out_meta = probe_video(out_mp4)
    assert out_meta.width == 1080
    assert out_meta.height == 1920
    assert has_audio_stream(out_mp4)
