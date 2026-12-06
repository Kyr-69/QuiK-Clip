"""DMCA-safe procedural FFmpeg SFX stinger generator (zero external asset files)."""

from __future__ import annotations

import math
from collections.abc import Sequence

VALID_SFX_PRESETS: tuple[str, ...] = ("subtle", "punchy", "none")

_MIN_TRIGGER_SPACING_SEC = 1.2
_MAX_TRIGGERS = 5
_END_MARGIN_SEC = 0.15

# (tonal_db, whoosh_db) pairs tuned so combined peak sits near target preset dB
_PRESET_GAINS_DB: dict[str, dict[str, tuple[float, float]]] = {
    "subtle": {
        "hook": (-15.0, -19.0),
        "impact": (-14.0, -19.0),
    },
    "punchy": {
        "hook": (-10.0, -14.0),
        "impact": (-9.0, -14.0),
    },
}


def normalize_sfx_preset(preset: str | None) -> str:
    """Return a valid lowercased SFX preset, defaulting to 'subtle' for empty/unknown values."""
    val = str(preset or "").strip().lower()
    return val if val in VALID_SFX_PRESETS else "subtle"


def _select_triggers(
    duration: float,
    hook_time: float | None,
    impact_times: Sequence[float],
    *,
    min_spacing: float = _MIN_TRIGGER_SPACING_SEC,
    max_triggers: int = _MAX_TRIGGERS,
) -> list[tuple[float, str]]:
    """Select, deduplicate, space, cap, and sort valid (timestamp, kind) SFX triggers."""
    max_ts = duration - _END_MARGIN_SEC
    if max_ts < 0.0:
        return []

    selected: list[tuple[float, str]] = []
    if hook_time is not None:
        ht = float(hook_time)
        if math.isfinite(ht) and 0.0 <= ht <= max_ts:
            selected.append((ht, "hook"))

    valid_impacts: list[float] = []
    for raw_t in impact_times:
        t = float(raw_t)
        if math.isfinite(t) and 0.0 <= t <= max_ts:
            valid_impacts.append(t)
    valid_impacts.sort()

    for t in valid_impacts:
        if len(selected) >= max_triggers:
            break
        if all(abs(t - prev_t) >= min_spacing - 1e-9 for prev_t, _ in selected):
            selected.append((t, "impact"))

    selected.sort(key=lambda item: item[0])
    return selected


def build_sfx_filter_chain(
    duration: float,
    *,
    preset: str = "subtle",
    hook_time: float | None = 0.08,
    impact_times: Sequence[float] = (),
    sample_rate: int = 48000,
    out_label: str = "sfx_bed",
) -> str | None:
    """Build an FFmpeg filter_complex fragment synthesizing a stereo procedural SFX bed.

    Returns ``None`` when ``preset`` resolves to ``"none"``, ``duration <= 0.1``,
    or no valid triggers fall inside ``[0.0, duration - 0.15]``.
    """
    eff_preset = normalize_sfx_preset(preset)
    if eff_preset == "none":
        return None
    dur = float(duration)
    if not math.isfinite(dur) or dur <= 0.1:
        return None

    triggers = _select_triggers(dur, hook_time, impact_times)
    if not triggers:
        return None

    sr = max(8000, int(sample_rate))
    clean_out = out_label.strip().strip("[]") or "sfx_bed"
    aformat = f"aformat=sample_rates={sr}:channel_layouts=stereo"
    gains = _PRESET_GAINS_DB[eff_preset]

    chains: list[str] = []
    layer_labels: list[str] = []

    for idx, (ts, kind) in enumerate(triggers):
        tone_db, whoosh_db = gains[kind]
        delay_ms = int(round(ts * 1000.0))
        delay_f = f",adelay={delay_ms}|{delay_ms},asetpts=PTS-STARTPTS" if delay_ms > 0 else ""
        lbl_a = f"_{clean_out}_s{idx}a"
        lbl_b = f"_{clean_out}_s{idx}b"

        if kind == "hook":
            # Warm upward sine pop (~0.22s) + crisp soft pink-noise whoosh
            chains.append(
                f"aevalsrc=0.95*sin(2*PI*(180*t+1600*t*t))*exp(-24*t):s={sr}:d=0.22,"
                f"lowpass=f=2400,afade=t=in:st=0:d=0.004,afade=t=out:st=0.14:d=0.08,"
                f"volume={tone_db:g}dB,{aformat}{delay_f}[{lbl_a}]"
            )
            chains.append(
                f"anoisesrc=color=pink:r={sr}:a=0.6:d=0.22:seed={101 + idx},"
                f"bandpass=f=1400:width_type=q:w=1.2,lowpass=f=3600,"
                f"afade=t=in:st=0:d=0.08,afade=t=out:st=0.09:d=0.13,"
                f"volume={whoosh_db:g}dB,{aformat}{delay_f}[{lbl_b}]"
            )
        else:
            # Tight low-mid pitch-drop punch thump (~0.18s) + quick air whoosh
            chains.append(
                f"aevalsrc=0.95*sin(2*PI*(52*t+3.667*(1-exp(-30*t))))*exp(-18*t):s={sr}:d=0.18,"
                f"lowpass=f=320,afade=t=in:st=0:d=0.003,afade=t=out:st=0.12:d=0.06,"
                f"volume={tone_db:g}dB,{aformat}{delay_f}[{lbl_a}]"
            )
            chains.append(
                f"anoisesrc=color=white:r={sr}:a=0.55:d=0.18:seed={201 + idx},"
                f"bandpass=f=900:width_type=q:w=1.0,lowpass=f=2400,"
                f"afade=t=in:st=0:d=0.025,afade=t=out:st=0.04:d=0.14,"
                f"volume={whoosh_db:g}dB,{aformat}{delay_f}[{lbl_b}]"
            )

        layer_labels.extend((lbl_a, lbl_b))

    mix_in = "".join(f"[{lbl}]" for lbl in layer_labels)
    chains.append(
        f"{mix_in}amix=inputs={len(layer_labels)}:duration=longest:normalize=0,"
        f"asetpts=PTS-STARTPTS,apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},{aformat}[{clean_out}]"
    )
    return ";".join(chains)
