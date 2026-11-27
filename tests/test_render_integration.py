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
from dropzone_clipper.reframe import build_blur_stack_filter
from dropzone_clipper.render import (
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
