"""Tests for v3.3 in-clip Streamer Credit Badge (ASS vector logos, safe zones, metadata & Publish Kit)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

import dropzone_clipper.publish_kit as publish_kit_mod
from dropzone_clipper.config import (
    CaptionsConfig,
    Config,
    RenderConfig,
    apply_overrides,
    config_to_dict,
    load_config,
)
from dropzone_clipper.publish_kit import build_publish_kit, format_post_copy, write_post_copy
from dropzone_clipper.render import (
    _ass_kick_logo_paths,
    _ass_twitch_logo_paths,
    _ass_youtube_logo_paths,
    _estimate_credit_text_width,
    build_ass_header,
    detect_credit_platform,
    render_clip_nvenc,
    write_ass_captions,
    write_clip_metadata,
)
from dropzone_clipper.reframe import build_blur_stack_filter
from dropzone_clipper.signals import WordTiming, probe_video

_POS_RE = re.compile(r"\\pos\((\d+),(\d+)\)")


def _extract_pos(line: str) -> tuple[int, int]:
    m = _POS_RE.search(line)
    assert m is not None, f"Expected \\pos(x,y) in line: {line}"
    return int(m.group(1)), int(m.group(2))


def test_credit_config_defaults_overrides_and_roundtrip(tmp_path: Path) -> None:
    cfg = Config()
    assert cfg.captions.credit_enabled is True
    assert cfg.captions.credit_text == ""
    assert cfg.captions.credit_platform == "auto"

    # Legacy JSON without credit fields loads cleanly with defaults
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"captions": {}}), encoding="utf-8")
    loaded_legacy = load_config(legacy, root_dir=tmp_path)
    assert loaded_legacy.captions.credit_enabled is True
    assert loaded_legacy.captions.credit_text == ""
    assert loaded_legacy.captions.credit_platform == "auto"

    # apply_overrides + config_to_dict -> JSON -> load_config round-trip
    custom = apply_overrides(
        cfg,
        {
            "captions": {
                "credit_enabled": False,
                "credit_text": "IShowSpeed",
                "credit_platform": "YouTube",
            }
        },
    )
    assert custom.captions.credit_enabled is False
    assert custom.captions.credit_text == "IShowSpeed"
    assert custom.captions.credit_platform == "youtube"

    rt = tmp_path / "rt.json"
    rt.write_text(json.dumps(config_to_dict(custom)), encoding="utf-8")
    reloaded = load_config(rt, root_dir=tmp_path)
    assert reloaded.captions.credit_enabled is False
    assert reloaded.captions.credit_text == "IShowSpeed"
    assert reloaded.captions.credit_platform == "youtube"


def test_detect_credit_platform_normalization() -> None:
    assert detect_credit_platform("https://www.youtube.com/watch?v=abc123") == "youtube"
    assert detect_credit_platform("https://youtu.be/xyz") == "youtube"
    assert detect_credit_platform("Youtube") == "youtube"
    assert detect_credit_platform("youtube:tab") == "youtube"
    assert detect_credit_platform("yt") == "youtube"

    assert detect_credit_platform("https://www.twitch.tv/videos/123456") == "twitch"
    assert detect_credit_platform("TwitchVod") == "twitch"
    assert detect_credit_platform("twitch") == "twitch"

    assert detect_credit_platform("https://kick.com/xqc/videos/abc") == "kick"
    assert detect_credit_platform("Kick") == "kick"
    assert detect_credit_platform("kick:vod") == "kick"
    assert detect_credit_platform("KickVOD") == "kick"

    assert detect_credit_platform("auto") == ""
    assert detect_credit_platform("none") == ""
    assert detect_credit_platform("") == ""
    assert detect_credit_platform(None) == ""
    assert detect_credit_platform("https://example.com/sidekick") == ""


def test_ass_header_includes_credit_styles() -> None:
    hdr = build_ass_header(CaptionsConfig(), RenderConfig())
    assert "Style: Credit,Fira Sans,30,&H00FFFFFF,&H00FFFFFF," in hdr
    assert "Style: CreditBg,Fira Sans,30,&H400B0B10,&H400B0B10," in hdr


def test_vector_logo_path_helpers() -> None:
    yt = _ass_youtube_logo_paths(14, 9, 30)
    assert len(yt) == 2
    assert yt[0][0] == "&H003300FF&"
    assert yt[1][0] == "&H00FFFFFF&"
    assert yt[0][1].startswith("m ") and " b " in yt[0][1]
    assert yt[1][1].startswith("m ") and yt[1][1].count(" l ") == 2

    tw = _ass_twitch_logo_paths(14, 9, 30)
    assert len(tw) == 2
    assert tw[0][0] == "&H00FF4691&"
    assert tw[1][0] == "&H00FFFFFF&"
    assert tw[0][1].startswith("m ")
    assert tw[1][1].count("m ") == 2  # two crisp vertical eye bars

    kk = _ass_kick_logo_paths(14, 9, 30)
    assert len(kk) == 2
    assert kk[0][0] == "&H0018FC53&"
    assert kk[1][0] == "&H00100B0B&"
    assert kk[0][1].startswith("m ") and " b " in kk[0][1]
    assert kk[1][1].startswith("m ") and " l " in kk[1][1]


@pytest.mark.parametrize(
    ("platform_in", "streamer", "bg_bgr", "fg_bgr"),
    [
        ("youtube", "IShowSpeed", "&H003300FF&", "&H00FFFFFF&"),
        ("https://www.twitch.tv/caseoh_", "CaseOh", "&H00FF4691&", "&H00FFFFFF&"),
        ("kick", "xQc", "&H0018FC53&", "&H00100B0B&"),
    ],
)
def test_write_ass_captions_platform_credit_badges(
    tmp_path: Path,
    platform_in: str,
    streamer: str,
    bg_bgr: str,
    fg_bgr: str,
) -> None:
    ass_path = tmp_path / f"{streamer.lower()}.ass"
    write_ass_captions(
        words=[WordTiming(0.2, 1.0, "clutch", 0.99)],
        clip_start=0.0,
        clip_end=10.0,
        ass_path=ass_path,
        hook_text="INSANE MOMENT",
        credit_text=streamer,
        credit_platform=platform_in,
    )
    lines = ass_path.read_text(encoding="utf-8").splitlines()
    l4 = [ln for ln in lines if ln.startswith("Dialogue: 4,") and ",CreditBg," in ln]
    l5 = [ln for ln in lines if ln.startswith("Dialogue: 5,") and ",CreditBg," in ln]
    l6 = [ln for ln in lines if ln.startswith("Dialogue: 6,") and ",CreditBg," in ln]
    l7 = [ln for ln in lines if ln.startswith("Dialogue: 7,") and ",Credit," in ln]

    assert len(l4) == 1
    assert len(l5) == 1
    assert len(l6) == 1
    assert len(l7) == 1

    # Persists full clip duration with smooth fade
    for ln in (l4[0], l5[0], l6[0], l7[0]):
        assert ",0:00:00.00,0:00:10.00," in ln
        assert r"\fad(180,180)" in ln

    assert r"\p1}" in l4[0] and r"{\p0}" in l4[0]
    assert f"\\1c{bg_bgr}" in l5[0] and r"\p1}" in l5[0]
    assert f"\\1c{fg_bgr}" in l6[0] and r"\p1}" in l6[0]
    assert l7[0].endswith(streamer)

    # Text positioned to the right of the pill origin & icon
    px, py = _extract_pos(l4[0])
    tx, ty = _extract_pos(l7[0])
    assert tx > px + 40
    assert ty == py + 24


def test_write_ass_captions_plain_text_and_config_fallback_and_disable(tmp_path: Path) -> None:
    # Plain-text credit (no platform / "none") renders pill + text without logo layers 5-6
    plain_ass = tmp_path / "plain.ass"
    write_ass_captions(
        words=[WordTiming(0.2, 1.0, "hello", 0.99)],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=plain_ass,
        credit_text="PlainStreamer",
        credit_platform="none",
    )
    plain_lines = plain_ass.read_text(encoding="utf-8").splitlines()
    assert len([ln for ln in plain_lines if ln.startswith("Dialogue: 4,") and ",CreditBg," in ln]) == 1
    assert len([ln for ln in plain_lines if ln.startswith("Dialogue: 5,")]) == 0
    assert len([ln for ln in plain_lines if ln.startswith("Dialogue: 6,")]) == 0
    l7 = [ln for ln in plain_lines if ln.startswith("Dialogue: 7,") and ",Credit," in ln]
    assert len(l7) == 1 and l7[0].endswith("PlainStreamer")

    # Config fallback when kwargs omitted
    cfg_ass = tmp_path / "cfg_credit.ass"
    write_ass_captions(
        words=[WordTiming(0.2, 1.0, "hello", 0.99)],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=cfg_ass,
        captions_config=CaptionsConfig(credit_enabled=True, credit_text="IShowSpeed", credit_platform="youtube"),
    )
    cfg_txt = cfg_ass.read_text(encoding="utf-8")
    assert "Dialogue: 4," in cfg_txt
    assert r"\1c&H003300FF&" in cfg_txt
    assert "IShowSpeed" in cfg_txt

    # credit_enabled=False suppresses all credit dialogue lines even with explicit kwargs
    off_ass = tmp_path / "disabled.ass"
    write_ass_captions(
        words=[WordTiming(0.2, 1.0, "hello", 0.99)],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=off_ass,
        captions_config=CaptionsConfig(credit_enabled=False, credit_text="IShowSpeed", credit_platform="youtube"),
        credit_text="IShowSpeed",
        credit_platform="youtube",
    )
    off_lines = [ln for ln in off_ass.read_text(encoding="utf-8").splitlines() if ln.startswith("Dialogue:")]
    assert not any(",CreditBg," in ln or ",Credit," in ln for ln in off_lines)


@pytest.mark.parametrize("safe_zone", ["none", "universal", "tiktok", "shorts", "reels"])
@pytest.mark.parametrize("mode", ["greenscreen", "blur", "split", "dual"])
def test_credit_badge_safe_zone_and_no_hook_overlap(
    tmp_path: Path,
    safe_zone: str,
    mode: str,
) -> None:
    ass_path = tmp_path / f"sz_{safe_zone}_{mode}.ass"
    write_ass_captions(
        words=[WordTiming(0.2, 1.0, "win", 0.99)],
        clip_start=0.0,
        clip_end=8.0,
        ass_path=ass_path,
        hook_text="WAIT FOR THIS INSANE ENDING",
        render_config=RenderConfig(width=1080, height=1920),
        mode=mode,
        safe_zone=safe_zone,
        credit_text="IShowSpeed",
        credit_platform="youtube",
    )
    lines = ass_path.read_text(encoding="utf-8").splitlines()
    hook_bg = next(ln for ln in lines if ln.startswith("Dialogue: 1,") and ",HookBg," in ln)
    credit_bg = next(ln for ln in lines if ln.startswith("Dialogue: 4,") and ",CreditBg," in ln)

    cx, cy = _extract_pos(credit_bg)
    _hx, hy = _extract_pos(hook_bg)
    # Credit badge sits safely inside top-left 9:16 safe zone
    assert 52 <= cx <= 80
    assert 124 <= cy <= 260
    # 2-line hook pill height is 2*int(58*1.18)+40 = 176 -> top is hy - 88
    hook_top = hy - 88
    credit_bottom = cy + 48
    assert credit_bottom <= hook_top - 12, (
        f"Credit bottom {credit_bottom} overlapped hook top {hook_top} for safe_zone={safe_zone}, mode={mode}"
    )


def test_write_clip_metadata_and_publish_kit_credit_attribution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. write_clip_metadata stores credit fields when provided
    mp4 = tmp_path / "clip_credit.mp4"
    mp4.write_bytes(b"fake-mp4")
    meta_path = write_clip_metadata(
        output_path=mp4,
        start=10.0,
        end=25.0,
        score=88.5,
        hook="INSANE CLUTCH",
        credit_text="IShowSpeed",
        credit_platform="https://www.youtube.com/watch?v=test",
    )
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["credit_text"] == "IShowSpeed"
    assert meta["credit_platform"] == "youtube"

    # Backward-compatible omission when empty
    mp4_plain = tmp_path / "clip_plain.mp4"
    mp4_plain.write_bytes(b"fake-mp4")
    meta_plain_path = write_clip_metadata(
        output_path=mp4_plain,
        start=0.0,
        end=10.0,
        score=50.0,
        hook="CLEAN WIN",
    )
    meta_plain = json.loads(meta_plain_path.read_text(encoding="utf-8"))
    assert "credit_text" not in meta_plain
    assert "credit_platform" not in meta_plain

    # 2. format_post_copy / write_post_copy formatting & backward compat
    assert format_post_copy("INSANE CLUTCH") == "INSANE CLUTCH\n#shorts #gaming #clips\n"
    assert (
        format_post_copy("INSANE CLUTCH", credit_text="IShowSpeed", credit_platform="youtube")
        == "INSANE CLUTCH\nCredit: IShowSpeed (YouTube)\n#shorts #gaming #clips\n"
    )
    assert (
        format_post_copy("NO WAY", credit_text="CaseOh", credit_platform="twitch")
        == "NO WAY\nCredit: CaseOh (Twitch)\n#shorts #gaming #clips\n"
    )
    assert (
        format_post_copy("BIG WIN", credit_text="xQc", credit_platform="kick")
        == "BIG WIN\nCredit: xQc (Kick)\n#shorts #gaming #clips\n"
    )
    assert (
        format_post_copy("BIG WIN", credit_text="PlainStreamer", credit_platform="none")
        == "BIG WIN\nCredit: PlainStreamer\n#shorts #gaming #clips\n"
    )

    post_p, post_txt = write_post_copy(
        tmp_path / "custom.post.txt",
        hook="CLIP IT",
        credit_text="IShowSpeed",
        credit_platform="youtube",
    )
    assert post_p.is_file()
    assert "Credit: IShowSpeed (YouTube)" in post_txt

    # 3. build_publish_kit reads credit from sibling/explicit .meta.json and clip_entry
    monkeypatch.setattr(publish_kit_mod, "extract_cover_frame", lambda *_a, **_kw: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_media_info", lambda _p: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_audio_channels", lambda _p: 2)

    kit_from_meta = build_publish_kit(
        {
            "clip": str(mp4),
            "meta": str(meta_path),
            "hook": "INSANE CLUTCH",
            "start": 10.0,
            "end": 25.0,
        }
    )
    assert "Credit: IShowSpeed (YouTube)" in kit_from_meta["post_text"]
    assert "Credit: IShowSpeed (YouTube)" in Path(kit_from_meta["post_file"]).read_text(encoding="utf-8")

    # Backward-compatible publish kit without credit omits Credit: line
    kit_no_credit = build_publish_kit(
        {
            "clip": str(mp4_plain),
            "meta": str(meta_plain_path),
            "hook": "CLEAN WIN",
            "start": 0.0,
            "end": 10.0,
        }
    )
    assert "Credit:" not in kit_no_credit["post_text"]


def test_ffmpeg_burns_credit_badge_ass_cleanly(tmp_path: Path) -> None:
    src_mp4 = tmp_path / "src.mp4"
    ass_path = tmp_path / "credit_burn.ass"
    out_mp4 = tmp_path / "out_credit.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=duration=0.5:size=1280x720:rate=30",
            "-c:v", "libx264", "-preset", "ultrafast",
            str(src_mp4),
        ],
        check=True,
    )
    ren_cfg = RenderConfig(width=1080, height=1920, fps=30, encoder="libx264", fallback_encoder="libx264")
    write_ass_captions(
        words=[WordTiming(0.05, 0.45, "speed", 0.99)],
        clip_start=0.0,
        clip_end=0.5,
        ass_path=ass_path,
        hook_text="IShowSpeed MOMENT",
        render_config=ren_cfg,
        safe_zone="universal",
        credit_text="IShowSpeed",
        credit_platform="youtube",
    )
    render_clip_nvenc(
        video_path=src_mp4,
        start=0.0,
        duration=0.4,
        layout_filter=build_blur_stack_filter(),
        ass_path=ass_path,
        output_path=out_mp4,
        fps=30,
        render_config=ren_cfg,
    )
    assert out_mp4.is_file()
    meta = probe_video(out_mp4)
    assert meta.width == 1080 and meta.height == 1920


def test_resolve_streamer_credit_priority_and_sources(tmp_path: Path) -> None:
    from dropzone_clipper.pipeline import _resolve_streamer_credit

    cfg = Config()

    # 1. Auto-detect from yt-dlp .info.json (IShowSpeed + Youtube -> ("IShowSpeed", "youtube"))
    info_json = tmp_path / "vod.info.json"
    info_json.write_text(
        json.dumps(
            {
                "channel": "IShowSpeed",
                "uploader": "IShowSpeed",
                "extractor_key": "Youtube",
                "webpage_url": "https://www.youtube.com/watch?v=abc123",
            }
        ),
        encoding="utf-8",
    )
    assert _resolve_streamer_credit("vod.mp4", cfg, info_json=info_json) == ("IShowSpeed", "youtube")

    # 2. Auto-detect from TwitchDownloaderCLI .chat.json
    chat_json = tmp_path / "vod.chat.json"
    chat_json.write_text(
        json.dumps({"streamer": {"name": "CaseOh"}, "comments": []}),
        encoding="utf-8",
    )
    assert _resolve_streamer_credit("vod.mp4", cfg, chat_path=chat_json) == ("CaseOh", "twitch")

    # 3. Auto-detect from probe_meta + source URL fallback
    assert _resolve_streamer_credit(
        "https://kick.com/xqc/videos/999",
        cfg,
        probe_meta={"channel": "xQc", "extractor_key": ""},
    ) == ("xQc", "kick")

    # 4. Explicit credit & platform overrides beat info_json; "none" yields plain text pill
    assert _resolve_streamer_credit(
        "vod.mp4",
        cfg,
        explicit_credit="CustomCreator",
        explicit_platform="twitch",
        info_json=info_json,
    ) == ("CustomCreator", "twitch")
    assert _resolve_streamer_credit(
        "vod.mp4",
        cfg,
        explicit_platform="none",
        info_json=info_json,
    ) == ("IShowSpeed", "")

    # 5. Disabled in config returns ("", "") unless explicit credit override is provided
    disabled_cfg = apply_overrides(cfg, {"captions": {"credit_enabled": False}})
    assert _resolve_streamer_credit("vod.mp4", disabled_cfg, info_json=info_json) == ("", "")
    assert _resolve_streamer_credit(
        "vod.mp4",
        disabled_cfg,
        explicit_credit="ForcedName",
        info_json=info_json,
    ) == ("ForcedName", "youtube")


def test_cli_credit_flags_parsing_and_overrides() -> None:
    from dropzone_clipper import build_cli_overrides, build_parser

    parser = build_parser()

    args_default = parser.parse_args(["run", "demo.mp4"])
    assert args_default.credit is None
    assert args_default.credit_platform == "auto"
    assert args_default.no_credit is False
    assert "captions" not in build_cli_overrides(args_default)

    args_explicit = parser.parse_args(
        ["run", "demo.mp4", "--credit", "IShowSpeed", "--credit-platform", "youtube"]
    )
    assert args_explicit.credit == "IShowSpeed"
    assert args_explicit.credit_platform == "youtube"
    ov_explicit = build_cli_overrides(args_explicit)
    assert ov_explicit["captions"]["credit_text"] == "IShowSpeed"
    assert ov_explicit["captions"]["credit_platform"] == "youtube"
    assert ov_explicit["captions"]["credit_enabled"] is True

    args_none = parser.parse_args(["run", "demo.mp4", "--credit", "PlainName", "--credit-platform", "none"])
    ov_none = build_cli_overrides(args_none)
    assert ov_none["captions"]["credit_platform"] == "none"

    args_no = parser.parse_args(["run", "demo.mp4", "--credit", "IShowSpeed", "--no-credit"])
    assert args_no.no_credit is True
    ov_no = build_cli_overrides(args_no)
    assert ov_no["captions"]["credit_enabled"] is False
    assert "credit_text" not in ov_no["captions"]


def test_mcp_credit_params_and_twitch_chat_pipeline_wiring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import dropzone_clipper.mcp_server as mcp_mod
    import dropzone_clipper.pipeline as pipeline_mod
    from dropzone_clipper.config import QueueConfig
    from dropzone_clipper.queue import JobQueue

    cfg = Config(queue=QueueConfig(db_path=str(tmp_path / "jobs.db")), root_dir=tmp_path)
    captured_jobs: list[dict] = []
    q = JobQueue(cfg, processor=lambda p: (captured_jobs.append(p) or {"ok": True}))
    server = mcp_mod.build_server(cfg, queue=q)

    def _call(name: str, args: dict) -> dict:
        res = asyncio.run(server.call_tool(name, args))
        if hasattr(res, "structured_content") and res.structured_content is not None:
            return res.structured_content
        if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
            return res[1]
        return res

    try:
        sub = _call(
            "submit_clip_job",
            {
                "source": "https://www.youtube.com/watch?v=test123",
                "credit_text": "IShowSpeed",
                "credit_platform": "youtube",
            },
        )
        assert sub.get("ok") is True

        bad_plat = _call(
            "submit_clip_job",
            {
                "source": "https://www.youtube.com/watch?v=test123",
                "credit_platform": "invalid_plat",
            },
        )
        assert "error" in bad_plat

        seg_captured: dict = {}

        def _fake_render_segment(source, start, end, config, **kwargs):
            seg_captured.update(kwargs)
            return {"ok": True, "start": start, "end": end}

        monkeypatch.setattr(mcp_mod, "pipeline_render_segment", _fake_render_segment)
        seg = _call(
            "render_segment",
            {
                "source": "https://www.twitch.tv/videos/123456",
                "start": 10.0,
                "end": 25.0,
                "credit_text": "CaseOh",
                "credit_platform": "twitch",
                "no_credit": False,
            },
        )
        assert seg.get("ok") is True
        assert seg_captured["credit_text"] == "CaseOh"
        assert seg_captured["credit_platform"] == "twitch"
        assert seg_captured["no_credit"] is False
    finally:
        q.shutdown(wait=True)

    assert captured_jobs and captured_jobs[0]["overrides"]["captions"] == {
        "credit_text": "IShowSpeed",
        "credit_enabled": True,
        "credit_platform": "youtube",
    }

    # Verify detect_highlights uses download_twitch_chat on Twitch VOD chat_only URL
    tw_chat = tmp_path / "twitch_123456.chat.json"
    tw_chat.write_text(
        json.dumps(
            {
                "streamer": {"name": "CaseOh"},
                "comments": [
                    {"content_offset_seconds": 10.0 + i * 0.2, "message": {"body": "KEKW CLIP IT"}, "commenter": {"name": f"u{i}"}}
                    for i in range(25)
                ]
                + [
                    {"content_offset_seconds": 120.0, "message": {"body": "hi"}, "commenter": {"name": "u99"}}
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: "/usr/bin/TwitchDownloaderCLI")
    monkeypatch.setattr(pipeline_mod, "download_twitch_chat", lambda _url, _out: tw_chat)
    monkeypatch.setattr(
        pipeline_mod,
        "probe_url_metadata",
        lambda *_a, **_kw: {"id": "123456", "channel": "CaseOh", "extractor_key": "TwitchVod", "duration": 180.0},
    )
    monkeypatch.setattr(
        pipeline_mod,
        "ingest_audio_and_chat",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("should not download full VOD audio on Twitch chat_only")),
    )
    det = pipeline_mod.detect_highlights(
        "https://www.twitch.tv/videos/123456",
        cfg,
        work_dir=tmp_path / "work",
        chat_only=True,
        max_clips=2,
    )
    assert det.get("ok") is True
    assert det["duration"] == 180.0
    assert len(det["candidates"]) >= 1


def test_config_json_null_credit_fields(tmp_path: Path) -> None:
    cfg_path = tmp_path / "null_credit.json"
    cfg_path.write_text(
        json.dumps(
            {
                "captions": {
                    "credit_text": None,
                    "credit_platform": None,
                }
            }
        ),
        encoding="utf-8",
    )
    loaded = load_config(cfg_path, root_dir=tmp_path)
    assert loaded.captions.credit_text == ""
    assert loaded.captions.credit_platform == "auto"

    overridden = apply_overrides(
        Config(root_dir=tmp_path),
        {"captions": {"credit_text": None, "credit_platform": None}},
    )
    assert overridden.captions.credit_text == ""
    assert overridden.captions.credit_platform == "auto"


def _extract_pill_width(credit_bg_line: str) -> int:
    # _ass_rounded_rect_path(w, h, r, ox=0, oy=0) starts at ox=0; max x coordinate equals pill width
    path_part = credit_bg_line.split(r"\p1}", 1)[1].split(r"{\p0}", 1)[0]
    nums = [int(n) for n in re.findall(r"-?\d+", path_part)]
    xs = nums[0::2]
    return max(xs) - min(xs)


def test_proportional_credit_pill_widths_and_pixel_truncation(tmp_path: Path) -> None:
    ren = RenderConfig(width=1080, height=1920)
    chrome_w = 14 + 30 + 10 + 18  # pad_l + icon + gap + pad_r = 72
    right_clear = 192  # universal safe_zone margin_r

    cases = [
        ("moistcr1tikal", "twitch"),
        ("IShowSpeed", "youtube"),
        ("WWWWWWWWWWWWWWWWWWWWWWWW", "twitch"),
        ("加藤純一チャンネル公式配信", "youtube"),
    ]
    widths: dict[str, int] = {}
    for name, plat in cases:
        ass_p = tmp_path / f"pill_{len(widths)}.ass"
        write_ass_captions(
            words=[],
            clip_start=0.0,
            clip_end=5.0,
            ass_path=ass_p,
            render_config=ren,
            safe_zone="universal",
            credit_text=name,
            credit_platform=plat,
        )
        lines = ass_p.read_text(encoding="utf-8").splitlines()
        bg_line = next(ln for ln in lines if ln.startswith("Dialogue: 4,") and ",CreditBg," in ln)
        txt_line = next(ln for ln in lines if ln.startswith("Dialogue: 7,") and ",Credit," in ln)
        px, _py = _extract_pos(bg_line)
        pill_w = _extract_pill_width(bg_line)
        rendered_text = txt_line.rsplit("}", 1)[-1]
        widths[name] = pill_w

        # Pill stays strictly inside right safe zone and fully wraps estimated text width
        assert px + pill_w <= ren.width - right_clear
        est_w = _estimate_credit_text_width(rendered_text, 30)
        assert pill_w >= chrome_w + est_w
        assert rendered_text == name

    # Narrow lowercase/digits ('moistcr1tikal') is tightly fitted (old naive formula produced 314px)
    assert widths["moistcr1tikal"] < 250
    assert widths["IShowSpeed"] < 245
    # Wide uppercase and CJK get proportionally wider pills (no right-edge overflow)
    assert widths["WWWWWWWWWWWWWWWWWWWWWWWW"] > 590
    assert widths["加藤純一チャンネル公式配信"] > 420
    assert widths["加藤純一チャンネル公式配信"] > widths["moistcr1tikal"] + 150

    # Over-wide CJK string truncates by pixel budget (not blind 28-char slice) and ends with '...'
    long_cjk = "加藤純一チャンネル公式配信" * 3  # 39 CJK chars -> > 1100px
    long_ass = tmp_path / "pill_long_cjk.ass"
    write_ass_captions(
        words=[],
        clip_start=0.0,
        clip_end=5.0,
        ass_path=long_ass,
        render_config=ren,
        safe_zone="universal",
        credit_text=long_cjk,
        credit_platform="youtube",
    )
    long_lines = long_ass.read_text(encoding="utf-8").splitlines()
    long_bg = next(ln for ln in long_lines if ln.startswith("Dialogue: 4,") and ",CreditBg," in ln)
    long_txt = next(ln for ln in long_lines if ln.startswith("Dialogue: 7,") and ",Credit," in ln)
    lpx, _ = _extract_pos(long_bg)
    lpill_w = _extract_pill_width(long_bg)
    rendered_long = long_txt.rsplit("}", 1)[-1]
    assert rendered_long.endswith("...")
    assert len(rendered_long) < len(long_cjk)
    assert lpx + lpill_w <= ren.width - right_clear
    assert chrome_w + _estimate_credit_text_width(rendered_long, 30) <= lpill_w


def test_format_post_copy_collapses_internal_newlines() -> None:
    copy = format_post_copy(
        "INSANE CLUTCH",
        credit_text="CaseOh\nFake\tLine\r\nLive",
        credit_platform="twitch",
    )
    assert copy == "INSANE CLUTCH\nCredit: CaseOh Fake Line Live (Twitch)\n#shorts #gaming #clips\n"


def test_twitch_chat_only_fails_fast_and_reuses_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod

    cfg = Config(root_dir=tmp_path)
    vod_url = "https://www.twitch.tv/videos/987654321"

    def _forbid_ingest(*_a, **_kw):
        raise AssertionError("ingest_audio_and_chat must NEVER be called for Twitch chat_only")

    monkeypatch.setattr(pipeline_mod, "ingest_audio_and_chat", _forbid_ingest)

    # 1. Missing TwitchDownloaderCLI fails fast in BOTH detect_highlights and run_pipeline
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: None)
    det_missing_cli = pipeline_mod.detect_highlights(vod_url, cfg, work_dir=tmp_path / "w1", chat_only=True)
    assert "error" in det_missing_cli
    assert "TwitchDownloaderCLI" in det_missing_cli["error"]

    run_missing_cli = pipeline_mod.run_pipeline(
        vod_url,
        cfg,
        work_dir=tmp_path / "w1",
        output_dir=tmp_path / "o1",
        chat_only=True,
    )
    assert "error" in run_missing_cli
    assert "TwitchDownloaderCLI" in run_missing_cli["error"]

    # 2. download_twitch_chat failure (returns None) fails fast without falling through
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: "/usr/bin/TwitchDownloaderCLI")
    monkeypatch.setattr(pipeline_mod, "download_twitch_chat", lambda *_a, **_kw: None)
    det_dl_fail = pipeline_mod.detect_highlights(vod_url, cfg, work_dir=tmp_path / "w2", chat_only=True)
    assert "error" in det_dl_fail
    run_dl_fail = pipeline_mod.run_pipeline(
        vod_url,
        cfg,
        work_dir=tmp_path / "w2",
        output_dir=tmp_path / "o2",
        chat_only=True,
    )
    assert "error" in run_dl_fail

    # 3. Missing explicit chat_path fails fast
    det_bad_chat = pipeline_mod.detect_highlights(
        vod_url,
        cfg,
        work_dir=tmp_path / "w2",
        chat_path=str(tmp_path / "nonexistent.chat.json"),
        chat_only=True,
    )
    assert "error" in det_bad_chat

    # 4. Existing non-empty cached wdir/ingest/twitch_<id>.chat.json is reused when not fresh
    w_cache = tmp_path / "w_cache"
    cached_chat = w_cache / "ingest" / "twitch_987654321.chat.json"
    cached_chat.parent.mkdir(parents=True, exist_ok=True)
    cached_chat.write_text(
        json.dumps(
            {
                "streamer": {"name": "moistcr1tikal"},
                "comments": [
                    {"content_offset_seconds": 12.0 + i * 0.2, "message": {"body": "KEKW CLIP IT"}, "commenter": {"name": f"u{i}"}}
                    for i in range(25)
                ]
                + [{"content_offset_seconds": 150.0, "message": {"body": "gg"}, "commenter": {"name": "u99"}}],
            }
        ),
        encoding="utf-8",
    )
    dl_calls: list[Path] = []
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: None)
    monkeypatch.setattr(
        pipeline_mod,
        "download_twitch_chat",
        lambda _url, out: (dl_calls.append(Path(out)) or cached_chat),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "probe_url_metadata",
        lambda *_a, **_kw: {"id": "987654321", "channel": "moistcr1tikal", "extractor_key": "TwitchVod", "duration": 200.0},
    )
    det_cached = pipeline_mod.detect_highlights(
        vod_url,
        cfg,
        work_dir=w_cache,
        chat_only=True,
        max_clips=2,
        fresh=False,
    )
    assert det_cached.get("ok") is True
    assert dl_calls == []

    # When fresh=True, cache is bypassed and download_twitch_chat IS invoked
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: "/usr/bin/TwitchDownloaderCLI")
    det_fresh = pipeline_mod.detect_highlights(
        vod_url,
        cfg,
        work_dir=w_cache,
        chat_only=True,
        max_clips=2,
        fresh=True,
    )
    assert det_fresh.get("ok") is True
    assert len(dl_calls) == 1


def test_non_chat_only_twitch_vod_does_not_duplicate_download_twitch_chat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod
    from dropzone_clipper.signals import VideoMeta

    cfg = Config(root_dir=tmp_path)
    vod_url = "https://www.twitch.tv/videos/555111222"
    fake_wav = tmp_path / "fake.wav"
    fake_wav.write_bytes(b"RIFF")

    monkeypatch.setattr(pipeline_mod, "probe_url_metadata", lambda *_a, **_kw: {})
    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: "/usr/bin/TwitchDownloaderCLI")
    monkeypatch.setattr(
        pipeline_mod,
        "ingest_audio_and_chat",
        lambda *_a, **_kw: {
            "audio_path": fake_wav,
            "info_json": None,
            "chat_path": None,
            "duration": 60.0,
        },
    )
    dup_calls: list[str] = []
    monkeypatch.setattr(
        pipeline_mod,
        "download_twitch_chat",
        lambda url, _out: (dup_calls.append(url) or None),
    )
    monkeypatch.setattr(
        pipeline_mod,
        "load_or_extract_signals",
        lambda **_kw: (VideoMeta(width=0, height=0, fps=0.0, duration=60.0), [], [], []),
    )
    monkeypatch.setattr(pipeline_mod, "_select_candidates", lambda **_kw: [])

    det = pipeline_mod.detect_highlights(vod_url, cfg, work_dir=tmp_path / "w_det", no_asr=True)
    assert det.get("ok") is True
    assert dup_calls == []

    run = pipeline_mod.run_pipeline(
        vod_url,
        cfg,
        work_dir=tmp_path / "w_run",
        output_dir=tmp_path / "o_run",
        no_asr=True,
    )
    assert run.get("ok") is True
    assert dup_calls == []


def test_render_segment_url_auto_detects_credit_via_probe_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod

    cfg = apply_overrides(Config(root_dir=tmp_path), {"asr": {"enabled": False}})
    fake_seg = tmp_path / "seg.mp4"
    fake_seg.write_bytes(b"fake")

    monkeypatch.setattr(pipeline_mod, "download_video_section", lambda *_a, **_kw: fake_seg)
    monkeypatch.setattr(
        pipeline_mod,
        "probe_url_metadata",
        lambda url, **_kw: {
            "channel": "CaseOh",
            "extractor_key": "TwitchVod" if "twitch" in url else "Youtube",
            "url": url,
        },
    )
    captured: dict = {}

    def _fake_render_one(**kwargs):
        captured.update(kwargs)
        return {"clip": str(kwargs["out_mp4"]), "start": 0.0, "end": 10.0}

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)

    res_tw = pipeline_mod.render_segment(
        "https://www.twitch.tv/videos/123456",
        10.0,
        20.0,
        cfg,
        work_dir=tmp_path / "w",
        output_dir=tmp_path / "o",
        no_asr=True,
    )
    assert res_tw.get("ok") is True
    assert captured["credit_text"] == "CaseOh"
    assert captured["credit_platform"] == "twitch"

    captured.clear()
    res_yt = pipeline_mod.render_segment(
        "https://www.youtube.com/watch?v=abc123",
        10.0,
        20.0,
        cfg,
        work_dir=tmp_path / "w",
        output_dir=tmp_path / "o",
        no_asr=True,
    )
    assert res_yt.get("ok") is True
    assert captured["credit_text"] == "CaseOh"
    assert captured["credit_platform"] == "youtube"

    # Network error in probe_url_metadata must NOT break rendering
    captured.clear()
    monkeypatch.setattr(
        pipeline_mod,
        "probe_url_metadata",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("network down")),
    )
    res_err = pipeline_mod.render_segment(
        "https://www.youtube.com/watch?v=abc123",
        10.0,
        20.0,
        cfg,
        work_dir=tmp_path / "w",
        output_dir=tmp_path / "o",
        no_asr=True,
    )
    assert res_err.get("ok") is True
    assert captured["credit_text"] == ""


def test_captions_disabled_with_explicit_credit_renders_credit_only_ass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod
    from dropzone_clipper.signals import VideoMeta

    cfg = apply_overrides(
        Config(root_dir=tmp_path),
        {
            "captions": {"enabled": False, "credit_enabled": True},
            "bg_music": {"enabled": False},
            "queue": {"cleanup_temp": False},
        },
    )
    src = tmp_path / "clip.mp4"
    src.write_bytes(b"fake")
    out_mp4 = tmp_path / "out.mp4"

    monkeypatch.setattr(
        pipeline_mod,
        "probe_video",
        lambda _p: VideoMeta(width=1280, height=720, fps=30.0, duration=10.0),
    )
    render_calls: list[dict] = []

    def _fake_render_nvenc(**kwargs):
        render_calls.append(kwargs)
        Path(kwargs["output_path"]).write_bytes(b"rendered")
        return Path(kwargs["output_path"])

    monkeypatch.setattr(pipeline_mod, "render_clip_nvenc", _fake_render_nvenc)

    res = pipeline_mod._render_one_clip(
        video_path=src,
        clip_start=0.0,
        clip_end=8.0,
        out_mp4=out_mp4,
        work_dir=tmp_path,
        config=cfg,
        mode="blur",
        hook="SHOULD NOT APPEAR",
        words=[WordTiming(0.2, 1.0, "ignored", 0.99)],
        credit_text="moistcr1tikal",
        credit_platform="twitch",
    )
    assert len(render_calls) == 1
    assert render_calls[0]["captions_enabled"] is True
    ass_path = render_calls[0]["ass_path"]
    assert ass_path is not None and Path(ass_path).is_file()
    ass_lines = Path(ass_path).read_text(encoding="utf-8").splitlines()
    dialogues = [ln for ln in ass_lines if ln.startswith("Dialogue:")]
    assert any(",CreditBg," in ln for ln in dialogues)
    assert any(",Credit," in ln and ln.endswith("moistcr1tikal") for ln in dialogues)
    assert not any(",WordPop," in ln for ln in dialogues)
    assert not any(",Hook," in ln or ",HookBg," in ln for ln in dialogues)
    assert res["credit_text"] == "moistcr1tikal"
    assert res["credit_platform"] == "twitch"


def test_check_environment_reports_twitch_downloader_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod

    cfg = Config(root_dir=tmp_path)

    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: None)
    res_missing = pipeline_mod.check_environment(cfg)
    assert "error" not in res_missing
    assert res_missing["twitch_downloader_cli"] == ""
    assert res_missing["ok"] is True

    monkeypatch.setattr(pipeline_mod, "find_twitch_downloader_cli", lambda: "/usr/local/bin/TwitchDownloaderCLI")
    res_found = pipeline_mod.check_environment(cfg)
    assert "error" not in res_found
    assert res_found["twitch_downloader_cli"] == "/usr/local/bin/TwitchDownloaderCLI"
    assert res_found["ok"] is True


def test_twitch_chat_fast_path_computes_clip_audio_bins_even_without_asr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.pipeline as pipeline_mod

    cfg = apply_overrides(
        Config(root_dir=tmp_path),
        {"asr": {"enabled": False}, "reframe": {"default_mode": "blur", "punch_zoom": True}},
    )
    vod_url = "https://www.twitch.tv/videos/444555666"
    wdir = tmp_path / "work"
    odir = tmp_path / "out"
    cached_chat = wdir / "ingest" / "twitch_444555666.chat.json"
    cached_chat.parent.mkdir(parents=True, exist_ok=True)
    cached_chat.write_text(
        json.dumps(
            {
                "streamer": {"name": "moistcr1tikal"},
                "comments": [
                    {"content_offset_seconds": 15.0 + i * 0.2, "message": {"body": "CLIP IT KEKW"}, "commenter": {"name": f"u{i}"}}
                    for i in range(25)
                ]
                + [{"content_offset_seconds": 120.0, "message": {"body": "gg"}, "commenter": {"name": "u99"}}],
            }
        ),
        encoding="utf-8",
    )
    fake_seg = tmp_path / "seg.mp4"
    fake_seg.write_bytes(b"fake")
    expected_bins = [{"t": 1.0, "db": -12.0, "centroid": 1200.0, "voice_ratio": 0.8}]

    monkeypatch.setattr(
        pipeline_mod,
        "probe_url_metadata",
        lambda *_a, **_kw: {"id": "444555666", "channel": "moistcr1tikal", "extractor_key": "TwitchVod", "duration": 150.0},
    )
    monkeypatch.setattr(pipeline_mod, "download_video_section", lambda *_a, **_kw: fake_seg)
    monkeypatch.setattr(pipeline_mod, "has_audio_stream", lambda _p: True)
    monkeypatch.setattr(pipeline_mod.subprocess, "run", lambda *_a, **_kw: subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(pipeline_mod, "compute_audio_bins", lambda _wav: expected_bins)

    captured_bins: list = []

    def _fake_render_one(**kwargs):
        captured_bins.append(kwargs.get("audio_bins"))
        return {"clip": str(kwargs["out_mp4"]), "start": 0.0, "end": 10.0, "score": 50.0, "virality": 50.0}

    monkeypatch.setattr(pipeline_mod, "_render_one_clip", _fake_render_one)

    res = pipeline_mod.run_pipeline(
        vod_url,
        cfg,
        mode="blur",
        max_clips=1,
        chat_only=True,
        no_asr=True,
        work_dir=wdir,
        output_dir=odir,
    )
    assert res.get("ok") is True
    assert captured_bins and captured_bins[0] == expected_bins


def test_configurable_post_copy_templates_and_publish_kit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dropzone_clipper.publish_kit as publish_kit_mod

    # 1. Default empty description/extra_lines preserves exact legacy output
    assert format_post_copy("INSANE CLUTCH") == "INSANE CLUTCH\n#shorts #gaming #clips\n"
    assert (
        format_post_copy(
            "INSANE CLUTCH",
            credit_text="CaseOh",
            credit_platform="twitch",
            music_credit="Music: Cozy Lofi",
        )
        == "INSANE CLUTCH\nCredit: CaseOh (Twitch)\nMusic: Cozy Lofi\n#shorts #gaming #clips\n"
    )

    # 2. Description + extra_lines + placeholders + unknown braces safety + whitespace collapse + custom max_hashtags
    rendered = format_post_copy(
        "NO WAY BRO",
        hashtags=["shorts", "#gaming", "#clips", "#twitch", "#viral", "#fyp"],
        music_credit="Music: Chill Ukulele",
        credit_text="IShowSpeed",
        credit_platform="youtube",
        description="Clip: {hook}\n  by {credit} on {platform} {unknown_brace}",
        extra_lines=[
            "Follow {handle} for daily clips!",
            "   ",
            "Full VOD on {platform}  \t  {unclosed",
        ],
        max_hashtags=5,
        handle="@dropzoneclips",
    )
    assert rendered == (
        "NO WAY BRO\n"
        "Clip: NO WAY BRO by IShowSpeed on YouTube {unknown_brace}\n"
        "Follow @dropzoneclips for daily clips!\n"
        "Full VOD on YouTube {unclosed\n"
        "Credit: IShowSpeed (YouTube)\n"
        "Music: Chill Ukulele\n"
        "#shorts #gaming #clips #twitch #viral\n"
    )

    # 3. max_hashtags clamped >= 1
    assert (
        format_post_copy("ONE TAG", hashtags=["#a", "#b", "#c"], max_hashtags=0)
        == "ONE TAG\n#a\n"
    )

    # 4. build_publish_kit wires kwargs & honors per-clip overrides
    mp4 = tmp_path / "demo_post.mp4"
    mp4.write_bytes(b"fake")
    monkeypatch.setattr(publish_kit_mod, "extract_cover_frame", lambda *_a, **_kw: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_media_info", lambda _p: None)
    monkeypatch.setattr(publish_kit_mod, "_probe_audio_channels", lambda _p: 2)

    kit_cfg = build_publish_kit(
        {
            "clip": str(mp4),
            "hook": "CLUTCH WIN",
            "credit_text": "CaseOh",
            "credit_platform": "twitch",
            "start": 0.0,
            "end": 12.0,
        },
        default_hashtags=("#shorts", "#gaming", "#clips", "#twitch", "#clutch"),
        description="Best play from {credit} ({platform})",
        extra_lines=("Follow {handle}", "Join Discord"),
        max_hashtags=5,
        handle="@dropzoneclips",
    )
    assert kit_cfg["post_text"] == (
        "CLUTCH WIN\n"
        "Best play from CaseOh (Twitch)\n"
        "Follow @dropzoneclips\n"
        "Join Discord\n"
        "Credit: CaseOh (Twitch)\n"
        "#shorts #gaming #clips #twitch #clutch"
    )

    # Per-clip description and extra_lines override kit defaults
    kit_override = build_publish_kit(
        {
            "clip": str(mp4),
            "hook": "CLUTCH WIN",
            "credit_text": "CaseOh",
            "credit_platform": "twitch",
            "description": "Custom clip desc for {hook}",
            "extra_lines": ["Sponsor: {handle}"],
            "start": 0.0,
            "end": 12.0,
        },
        description="Fallback desc",
        extra_lines=("Fallback line",),
        max_hashtags=2,
        handle="@dropzoneclips",
    )
    assert kit_override["post_text"] == (
        "CLUTCH WIN\n"
        "Custom clip desc for CLUTCH WIN\n"
        "Sponsor: @dropzoneclips\n"
        "Credit: CaseOh (Twitch)\n"
        "#shorts #gaming"
    )

