import json
from pathlib import Path

from dropzone_clipper import build_cli_overrides, build_parser
from dropzone_clipper.config import (
    BgMusicConfig,
    Config,
    apply_overrides,
    config_to_dict,
    load_config,
    resolve_bg_music_config,
)


def test_default_config_values() -> None:
    cfg = Config()
    assert cfg.detection.max_clips == 0
    assert cfg.detection.min_virality_score == 45.0
    assert cfg.detection.highlight_top_k == 5
    assert cfg.detection.min_duration_sec == 18.0
    assert cfg.detection.max_duration_sec == 55.0
    assert cfg.detection.pre_padding_sec == 5.0
    assert cfg.detection.post_padding_sec == 4.0
    assert cfg.detection.min_gap_sec == 45.0
    assert cfg.detection.weights.audio_zscore == 0.35
    assert cfg.detection.weights.chat_velocity == 0.40
    assert cfg.detection.weights.transcript_hooks == 0.25
    assert "no way" in cfg.detection.hook_keywords
    assert cfg.bg_music.enabled is True
    assert cfg.bg_music.ducking.ratio == 8.0
    assert cfg.render.width == 1080
    assert cfg.render.height == 1920
    assert cfg.render.fps == 30
    assert cfg.reframe.default_mode == "split"
    assert cfg.queue.max_workers in (1, 2)
    assert not hasattr(cfg, "tiers")


def test_load_config_from_file_and_overrides(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({
            "detection": {"max_clips": 4, "min_gap_sec": 60.0},
            "queue": {"max_workers": 99, "cleanup_temp": False},
        }),
        encoding="utf-8",
    )
    cfg = load_config(cfg_file, root_dir=tmp_path)
    assert cfg.detection.max_clips == 4
    assert cfg.detection.min_gap_sec == 60.0
    assert cfg.queue.max_workers == 2  # clamped to [1, 2]
    assert cfg.queue.cleanup_temp is False

    overridden = apply_overrides(cfg, {"detection": {"max_clips": 2}})
    assert overridden.detection.max_clips == 2
    assert cfg.detection.max_clips == 4  # original unchanged


def test_repo_config_json_has_all_nine_sections() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    example_cfg = repo_root / "config.example.json"
    assert example_cfg.is_file()
    expected_sections = {
        "detection", "asr", "captions", "reframe",
        "bg_music", "render", "queue", "paths", "server",
    }
    for cfg_path in [p for p in (example_cfg, repo_root / "config.json") if p.is_file()]:
        cfg = load_config(cfg_path, root_dir=repo_root)
        as_dict = config_to_dict(cfg)
        assert expected_sections.issubset(as_dict.keys())
        assert "tiers" not in as_dict
        assert cfg.bg_music.preset == "chill_ukulele"
        assert cfg.captions.font == "Fira Sans"
        assert cfg.reframe.default_mode == "split"


def test_resolve_bg_music_config_presets() -> None:
    base = BgMusicConfig(preset="ambient_brown")
    resolved = resolve_bg_music_config(base)
    assert resolved.base_volume == 0.035
    assert resolved.eq.highpass_hz == 60
    assert resolved.eq.lowpass_hz == 450
    assert resolved.ambient_fallback.type == "brown"
    assert resolved.ambient_fallback.volume == 0.035
    assert resolved.ducking.ratio == 4.0

    comedy = resolve_bg_music_config(BgMusicConfig(preset="comedy_gaming"))
    assert comedy.base_volume == 0.13
    assert comedy.ambient_fallback.type == "none"
    assert comedy.ducking.ratio == 9.0


def test_cli_non_none_defaults_do_not_clobber_config() -> None:
    parser = build_parser()
    args = parser.parse_args(["run", "video.mp4"])
    assert args.mode is None
    assert args.len is None
    assert args.top is None
    assert args.fps is None
    assert args.whisper is None
    assert args.overlay is None
    assert args.handle is None
    assert args.chat_bin is None
    assert args.pre_roll is None
    assert args.work_dir is None
    assert args.output_dir is None
    assert build_cli_overrides(args) == {}

    args_ov = parser.parse_args(["run", "video.mp4", "--bg-preset", "cozy_lofi", "--no-bg-music", "--fps", "60"])
    ov = build_cli_overrides(args_ov)
    assert ov == {"bg_music": {"preset": "cozy_lofi", "enabled": False}, "render": {"fps": 60}}


def test_server_config_defaults_overrides_and_env_api_keys(tmp_path: Path, monkeypatch) -> None:
    cfg = Config()
    assert cfg.server.transport == "stdio"
    assert cfg.server.host == "127.0.0.1"
    assert cfg.server.port == 8000
    assert cfg.server.path == "/mcp"
    assert cfg.server.stateless_http is False
    assert cfg.server.public_base_url == ""
    assert cfg.server.allowed_hosts == ()
    assert cfg.server.allowed_origins == ()
    assert cfg.server.api_keys == {}

    repo_root = Path(__file__).resolve().parents[1]
    example_cfg = repo_root / "config.example.json"
    assert example_cfg.is_file()
    for cfg_path in [p for p in (example_cfg, repo_root / "config.json") if p.is_file()]:
        repo_cfg = load_config(cfg_path, root_dir=repo_root)
        assert repo_cfg.server.api_keys == {}

    ov = apply_overrides(cfg, {
        "server": {
            "transport": "streamable-http",
            "port": 9000,
            "public_base_url": "https://clip.example.com",
        }
    })
    assert ov.server.transport == "streamable-http"
    assert ov.server.port == 9000
    assert ov.server.public_base_url == "https://clip.example.com"

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps({"server": {"api_keys": {"tok_cfg": {"user_id": "u1"}}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv(
        "DROPZONE_API_KEYS_JSON",
        json.dumps({"tok_env": {"user_id": "u2", "tier": "pro"}}),
    )
    loaded = load_config(cfg_file, root_dir=tmp_path)
    assert loaded.server.api_keys["tok_cfg"] == {"user_id": "u1"}
    assert loaded.server.api_keys["tok_env"] == {"user_id": "u2"}


def test_v320_config_defaults_clamping_and_json_roundtrip(tmp_path: Path) -> None:
    # Safe defaults on fresh Config()
    cfg = Config()
    assert cfg.captions.export_srt is True
    assert cfg.captions.llm_proofread is False
    assert cfg.render.render_workers == 1
    assert cfg.render.trim_silence is False
    assert cfg.render.min_silence_sec == 0.7
    assert cfg.render.sfx_enabled is False
    assert cfg.render.sfx_preset == "subtle"

    # Backward-compatible load when older JSON omits all v3.2.0 fields
    legacy_file = tmp_path / "legacy.json"
    legacy_file.write_text(json.dumps({"captions": {}, "render": {}}), encoding="utf-8")
    legacy = load_config(legacy_file, root_dir=tmp_path)
    assert legacy.captions.export_srt is True
    assert legacy.captions.llm_proofread is False
    assert legacy.render.render_workers == 1
    assert legacy.render.trim_silence is False
    assert legacy.render.min_silence_sec == 0.7
    assert legacy.render.sfx_enabled is False
    assert legacy.render.sfx_preset == "subtle"

    # render_workers clamped to [1, 4] on load & overrides
    hi_file = tmp_path / "hi.json"
    hi_file.write_text(json.dumps({"render": {"render_workers": 99}}), encoding="utf-8")
    assert load_config(hi_file, root_dir=tmp_path).render.render_workers == 4

    lo_file = tmp_path / "lo.json"
    lo_file.write_text(json.dumps({"render": {"render_workers": 0}}), encoding="utf-8")
    assert load_config(lo_file, root_dir=tmp_path).render.render_workers == 1

    # apply_overrides + config_to_dict -> JSON -> load_config round-trip
    custom = apply_overrides(
        cfg,
        {
            "captions": {"export_srt": False, "llm_proofread": True},
            "render": {
                "render_workers": 3,
                "trim_silence": True,
                "min_silence_sec": 0.45,
                "sfx_enabled": True,
                "sfx_preset": "punchy",
            },
        },
    )
    rt_file = tmp_path / "roundtrip.json"
    rt_file.write_text(json.dumps(config_to_dict(custom)), encoding="utf-8")
    reloaded = load_config(rt_file, root_dir=tmp_path)
    assert reloaded.captions.export_srt is False
    assert reloaded.captions.llm_proofread is True
    assert reloaded.render.render_workers == 3
    assert reloaded.render.trim_silence is True
    assert reloaded.render.min_silence_sec == 0.45
    assert reloaded.render.sfx_enabled is True
    assert reloaded.render.sfx_preset == "punchy"

    # Bundled and root config.example.json remain byte-for-byte identical
    repo_root = Path(__file__).resolve().parents[1]
    assert (repo_root / "config.example.json").read_bytes() == (
        repo_root / "src" / "dropzone_clipper" / "data" / "config.example.json"
    ).read_bytes()


def test_post_copy_config_defaults_clamping_and_roundtrip(tmp_path: Path) -> None:
    cfg = Config()
    assert cfg.render.post_description == ""
    assert cfg.render.post_extra_lines == ()
    assert cfg.render.max_hashtags == 4

    # Backward-compatible load when older JSON omits post copy fields
    legacy_file = tmp_path / "legacy_post.json"
    legacy_file.write_text(json.dumps({"render": {"fps": 30}}), encoding="utf-8")
    legacy = load_config(legacy_file, root_dir=tmp_path)
    assert legacy.render.post_description == ""
    assert legacy.render.post_extra_lines == ()
    assert legacy.render.max_hashtags == 4

    # Clamping max_hashtags >= 1
    zero_tags_file = tmp_path / "zero_tags.json"
    zero_tags_file.write_text(json.dumps({"render": {"max_hashtags": 0}}), encoding="utf-8")
    assert load_config(zero_tags_file, root_dir=tmp_path).render.max_hashtags == 1

    # apply_overrides + config_to_dict -> JSON -> load_config round-trip
    custom = apply_overrides(
        cfg,
        {
            "render": {
                "post_description": "Best moment from {credit} on {platform}!",
                "post_extra_lines": ["Follow {handle} for daily clips", "Full VOD on {platform}"],
                "max_hashtags": 6,
            }
        },
    )
    assert custom.render.post_description == "Best moment from {credit} on {platform}!"
    assert custom.render.post_extra_lines == ("Follow {handle} for daily clips", "Full VOD on {platform}")
    assert custom.render.max_hashtags == 6

    rt_file = tmp_path / "post_roundtrip.json"
    rt_file.write_text(json.dumps(config_to_dict(custom)), encoding="utf-8")
    reloaded = load_config(rt_file, root_dir=tmp_path)
    assert reloaded.render.post_description == custom.render.post_description
    assert reloaded.render.post_extra_lines == custom.render.post_extra_lines
    assert reloaded.render.max_hashtags == 6

