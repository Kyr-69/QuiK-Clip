"""Highlight window selection and cut/word boundary snapping."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import urllib.request
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from .config import DetectionConfig
from .signals import WordTiming, merge_subwords

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", flags=re.IGNORECASE | re.DOTALL)
_UNCLOSED_THINK_RE = re.compile(r"<think>.*\Z", flags=re.IGNORECASE | re.DOTALL)


def log_err(msg: str) -> None:
    """Write diagnostic logs to stderr only so stdio MCP remains uncorrupted."""
    sys.stderr.write(f"{msg.rstrip()}\n")
    sys.stderr.flush()


def _strip_think_blocks(text: str) -> str:
    """Remove <think>...</think> reasoning blocks emitted by reasoning models."""
    cleaned = _THINK_BLOCK_RE.sub("", text or "")
    cleaned = _UNCLOSED_THINK_RE.sub("", cleaned)
    return cleaned.strip()


def _robust_scale(values: np.ndarray) -> tuple[float, float]:
    """Return (median, robust_scale) using MAD with fallback to std or 1.0."""
    if values.size == 0:
        return 0.0, 1.0
    med = float(np.median(values))
    mad = float(np.median(np.abs(values - med)))
    if mad > 1e-6:
        return med, 1.4826 * mad
    std = float(np.std(values))
    return med, (std if std > 1e-6 else 1.0)

CLIP_TRIGGER_PHRASES: tuple[str, ...] = (
    "clip that",
    "clip it",
    "make a clip",
    "save that",
    "clip this",
    "someone clip",
    "chat clip",
)


@dataclass(frozen=True)
class ClipCandidate:
    start: float
    end: float
    peak: float
    score: float
    hook: str = ""
    reason: str = ""
    score_breakdown: dict[str, float] = field(default_factory=dict)
    virality_rank: int = 0
    highlighted: bool = False


def _candidate_virality(cand: ClipCandidate) -> float:
    sb = cand.score_breakdown or {}
    val = _to_finite_float(sb.get("virality"))
    if val is not None:
        return round(max(0.0, min(100.0, val)), 1)
    return 0.0


def _item_virality(item: dict[str, Any]) -> float:
    sb = item.get("score_breakdown")
    if isinstance(sb, dict) and sb.get("virality") is not None:
        val = _to_finite_float(sb.get("virality"))
        if val is not None:
            return round(max(0.0, min(100.0, val)), 1)
    val = _to_finite_float(item.get("virality"))
    if val is not None:
        return round(max(0.0, min(100.0, val)), 1)
    return 0.0


def rank_and_highlight_candidates(
    candidates: list[ClipCandidate],
    highlight_top_k: int = 5,
) -> list[ClipCandidate]:
    """Sort candidates by (virality, score) descending and mark top K as highlighted."""
    if not candidates:
        return []
    top_k = max(0, int(highlight_top_k))
    ordered = sorted(
        candidates,
        key=lambda c: (-_candidate_virality(c), -float(c.score), float(c.start)),
    )
    return [
        replace(
            c,
            virality_rank=rank,
            highlighted=(top_k > 0 and rank <= top_k),
        )
        for rank, c in enumerate(ordered, start=1)
    ]


def apply_virality_highlights(
    items: list[dict[str, Any]],
    highlight_top_k: int = 5,
) -> list[dict[str, Any]]:
    """Rank clip/candidate dicts by (virality, score) descending and attach rank/highlight badges."""
    if not items:
        return []
    top_k = max(0, int(highlight_top_k))
    ordered = sorted(
        items,
        key=lambda it: (
            -_item_virality(it),
            -(_to_finite_float(it.get("score")) or 0.0),
            _to_finite_float(it.get("start")) or 0.0,
        ),
    )
    ranked: list[dict[str, Any]] = []
    for rank, raw in enumerate(ordered, start=1):
        vir = _item_virality(raw)
        is_hi = top_k > 0 and rank <= top_k
        out = dict(raw)
        out["virality"] = vir
        out["virality_rank"] = rank
        out["highlighted"] = is_hi
        out["badge"] = f"TOP {top_k}" if is_hi else ""
        ranked.append(out)
    return ranked


def llm_configured() -> bool:
    """Return True iff both QUIK_CLIP_LLM_BASE_URL and QUIK_CLIP_LLM_MODEL are non-empty."""
    return bool(
        os.environ.get("QUIK_CLIP_LLM_BASE_URL", "").strip()
        and os.environ.get("QUIK_CLIP_LLM_MODEL", "").strip()
    )


def _nearest_snap(target: float, anchors: list[float], max_delta: float = 0.8) -> float:
    best = target
    best_dist = max_delta
    for a in anchors:
        dist = abs(a - target)
        if dist < best_dist:
            best = a
            best_dist = dist
    return round(best, 3)


def _nearest_snap_bounded(
    target: float,
    anchors: list[float],
    lo: float,
    hi: float,
    max_delta: float = 1.0,
) -> float:
    best = target
    best_dist = max_delta
    for a in anchors:
        if a < lo - 1e-9 or a > hi + 1e-9:
            continue
        dist = abs(a - target)
        if dist < best_dist:
            best = a
            best_dist = dist
    return round(max(lo, min(hi, best)), 3)


def _clamp_and_snap_window(
    start: float,
    end: float,
    duration: float,
    min_dur: float,
    max_dur: float,
    sorted_starts: list[float],
    sorted_ends: list[float],
    merged_words: list[WordTiming],
    snap_to_sentence: bool,
    snap_max_delta: float,
) -> tuple[float, float]:
    """Clamp [start, end] into [min_dur, max_dur] without slicing mid-word when snapping is enabled."""
    start = max(0.0, min(duration, start))
    end = max(start, min(duration, end))

    if (end - start) > max_dur:
        clamped_end = min(duration, start + max_dur)
        if snap_to_sentence and sorted_ends:
            lo_e = min(clamped_end, start + min_dur)
            end = _nearest_snap_bounded(clamped_end, sorted_ends, lo_e, clamped_end, max_delta=snap_max_delta)
        else:
            end = clamped_end

    if (end - start) < min_dur and duration >= min_dur:
        clamped_end = min(duration, start + min_dur)
        if snap_to_sentence and sorted_ends and clamped_end - start >= min_dur - 1e-6:
            hi_e = min(duration, start + max_dur)
            end = _nearest_snap_bounded(clamped_end, sorted_ends, clamped_end, hi_e, max_delta=snap_max_delta)
        else:
            end = clamped_end
        if (end - start) < min_dur:
            clamped_start = max(0.0, end - min_dur)
            if snap_to_sentence and sorted_starts:
                lo_s = max(0.0, end - max_dur)
                start = _nearest_snap_bounded(clamped_start, sorted_starts, lo_s, clamped_start, max_delta=snap_max_delta)
            else:
                start = clamped_start

    # Avoid slicing mid-word if snapping is active and an intact word boundary fits [min_dur, max_dur]
    if snap_to_sentence and merged_words:
        eff_min = min_dur if duration >= min_dur else 1.0
        for w in merged_words:
            if w.start < end - 1e-3 and end < w.end - 1e-3:
                if w.end <= duration and (w.end - start) <= max_dur:
                    end = w.end
                elif (w.start - start) >= eff_min:
                    end = w.start
                break
        for w in merged_words:
            if w.start < start - 1e-3 and start < w.end - 1e-3:
                if w.start >= 0.0 and (end - w.start) <= max_dur:
                    start = w.start
                elif (end - w.end) >= eff_min:
                    start = w.end
                break

    return round(start, 3), round(end, 3)


def _build_boundary_anchors(
    merged_words: list[WordTiming],
    scenes: list[float],
) -> tuple[list[float], list[float]]:
    start_anchors = set(scenes)
    end_anchors = set(scenes)
    for idx_w, w in enumerate(merged_words):
        prev_w = merged_words[idx_w - 1] if idx_w > 0 else None
        next_w = merged_words[idx_w + 1] if idx_w + 1 < len(merged_words) else None
        if prev_w is None or (w.start - prev_w.end) >= 0.30 or prev_w.word.rstrip("\"')").endswith((".", "?", "!")):
            start_anchors.add(w.start)
        if next_w is None or (next_w.start - w.end) >= 0.30 or w.word.rstrip("\"')").endswith((".", "?", "!")):
            end_anchors.add(w.end)
    return sorted(start_anchors), sorted(end_anchors)


_FILLER_WORDS = {
    "uh", "um", "umm", "uhh", "er", "ah", "yeah", "yep", "nah",
    "like", "bro", "chat", "wait", "so", "well", "okay", "ok", "yo",
    "hey", "man", "guys", "literally", "actually", "honestly", "right",
}

_DANGLING_END_WORDS = {
    "or", "and", "but", "the", "a", "an", "to", "of", "in", "on", "at",
    "for", "with", "from", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "don't", "didn't", "can't",
    "won't", "doesn't", "isn't", "aren't", "wasn't", "weren't", "haven't",
    "hasn't", "wouldn't", "couldn't", "shouldn't", "i", "you", "we", "they",
    "he", "she", "it", "my", "your", "our", "their", "his", "her", "its",
    "this", "that", "these", "those", "whole", "very", "really", "just",
    "like", "so", "if", "when", "because", "as", "into", "about", "than",
    "then", "not", "no", "also", "still", "gonna", "wanna", "gotta",
}

_INTERJECTION_WORDS = {
    "hold", "on", "wait", "bro", "bruh", "chat", "okay", "ok",
    "yo", "hey", "whoa", "woah", "uh", "um", "umm", "uhh",
    "yeah", "yep", "nah", "man", "guys", "alright", "bet", "huh",
}

_TRAILING_ADDRESS_FILLERS = {"bro", "bruh", "chat", "man", "guys", "yo"}


def _clean_token(word: str) -> str:
    return word.strip(",.?!;:\"'()-[]")


def _resolve_hook_span(
    trimmed: list[WordTiming],
    max_chars: int,
) -> tuple[list[WordTiming], list[str], bool] | None:
    """Select a clean 2-6 word span fitting max_chars without dangling trailing words."""
    pairs = [(w, _clean_token(w.word)) for w in trimmed]
    pairs = [(w, tok) for w, tok in pairs if tok]
    if len(pairs) < 2:
        return None

    max_k = min(len(pairs), 6)
    best_k = 0
    for k in range(2, max_k + 1):
        cand_tokens = [tok for _, tok in pairs[:k]]
        text = " ".join(t.upper() for t in cand_tokens)
        if len(text) > max_chars:
            break
        end_low = cand_tokens[-1].lower()
        if end_low in _DANGLING_END_WORDS:
            continue
        if k > 2 and end_low in _TRAILING_ADDRESS_FILLERS:
            continue
        best_k = k

    if best_k < 2:
        return None

    span_words = [w for w, _ in pairs[:best_k]]
    span_tokens = [tok for _, tok in pairs[:best_k]]
    is_complete = best_k == len(pairs) or (
        best_k == len(pairs) - 1 and pairs[-1][1].lower() in _TRAILING_ADDRESS_FILLERS
    )
    return span_words, span_tokens, is_complete


def derive_hook_text(
    words: list[WordTiming],
    clip_start: float,
    clip_end: float,
    fallback: str = "WAIT FOR IT",
    peak: float | None = None,
    audio_bins: list[dict[str, float]] | None = None,
    detection: DetectionConfig | None = None,
) -> str:
    """Derive a punchy 2-6 word uppercase hook banner, avoiding fragments and repetitive filler."""
    eff_fallback = detection.hook_fallback if detection is not None else fallback
    max_chars = int(detection.hook_max_chars) if detection is not None else 34
    filler_set = ({w.lower() for w in detection.filler_words} if detection is not None else _FILLER_WORDS)
    combined_filler = filler_set | _INTERJECTION_WORDS
    raw_keywords = detection.hook_keywords if detection is not None else DetectionConfig.hook_keywords
    parsed_kws = [tuple(k.strip().lower().split()) for k in raw_keywords if k.strip()]

    words = merge_subwords(words)
    in_win = [w for w in words if w.end > clip_start and w.start < clip_end and _clean_token(w.word)]
    if not in_win:
        return eff_fallback

    db_map: dict[int, float] = {}
    if audio_bins:
        for b in audio_bins:
            db_map[max(0, int(b["t"]))] = float(b["db"])

    # Split into natural clauses on pauses (>0.6s) or sentence punctuation
    clauses: list[list[WordTiming]] = []
    cur: list[WordTiming] = []
    for w in in_win:
        if cur and (w.start - cur[-1].end > 0.6 or cur[-1].word.rstrip("\"')").endswith((".", "?", "!"))):
            clauses.append(cur)
            cur = []
        cur.append(w)
    if cur:
        clauses.append(cur)

    # Also consider clean sub-clauses after a short leading interjection/comma
    candidate_clauses: list[list[WordTiming]] = []
    for clause in clauses:
        candidate_clauses.append(clause)
        for idx in range(min(3, len(clause) - 2)):
            if clause[idx].word.rstrip("\"')").endswith(","):
                sub = clause[idx + 1 :]
                if len(sub) >= 2:
                    candidate_clauses.append(sub)

    best_phrase = ""
    best_score = -1e9
    min_accept_score = 2.0
    target_t = peak if peak is not None else (clip_start + 3.0)

    for clause in candidate_clauses:
        # Strip leading filler tokens
        trimmed = list(clause)
        while len(trimmed) > 2 and _clean_token(trimmed[0].word).lower() in filler_set:
            trimmed.pop(0)
        if len(trimmed) < 2:
            continue

        resolved = _resolve_hook_span(trimmed, max_chars=max_chars)
        if resolved is None:
            continue
        span, tokens, is_complete = resolved
        lower_tokens = [t.lower() for t in tokens]

        # Reject repetitive filler phrases (e.g. 'HOLD ON HOLD ON')
        unique_ratio = len(set(lower_tokens)) / float(len(lower_tokens))
        if unique_ratio < 0.7:
            continue

        # Reject phrases composed mostly of filler/interjections
        non_filler = sum(1 for t in lower_tokens if t not in combined_filler)
        content_tokens = [
            t for t in lower_tokens
            if t not in combined_filler and t not in _DANGLING_END_WORDS
        ]
        if non_filler == 0 or not content_tokens or (non_filler / float(len(lower_tokens))) < 0.5:
            continue

        t_mid = 0.5 * (span[0].start + span[-1].end)
        avg_prob = sum(w.prob for w in span) / len(span)
        db_val = db_map.get(int(t_mid), -35.0)

        # Check hook keyword matches
        kw_bonus = 0.0
        for kw_tokens in parsed_kws:
            klen = len(kw_tokens)
            if klen == 0 or klen > len(lower_tokens):
                continue
            if any(
                tuple(lower_tokens[i : i + klen]) == kw_tokens
                for i in range(len(lower_tokens) - klen + 1)
            ):
                kw_bonus = 1.2
                break

        has_punct = span[-1].word.rstrip("\"')").endswith((".", "?", "!"))
        complete_bonus = (1.4 if is_complete else -0.4) + (0.4 if has_punct else 0.0)
        content_density = len(content_tokens) / float(len(lower_tokens))
        early_bonus = 1.0 if (t_mid - clip_start) <= 8.0 else 0.0
        peak_bonus = max(0.0, 1.5 - abs(t_mid - target_t) * 0.25)
        length_bonus = 0.8 if 3 <= len(tokens) <= 5 else (0.6 if len(tokens) == 6 else 0.35)

        score = (
            early_bonus
            + peak_bonus
            + length_bonus
            + complete_bonus
            + kw_bonus
            + content_density * 1.4
            + avg_prob * 1.5
            + (db_val + 40.0) * 0.05
        )
        candidate_text = " ".join(t.upper() for t in tokens).rstrip(",;:.-").strip()
        if candidate_text and score >= min_accept_score and score > best_score:
            best_score = score
            best_phrase = candidate_text

    heuristic = best_phrase or eff_fallback
    return enhance_hook_with_llm(words, clip_start, clip_end, heuristic, max_chars=max_chars)


def enhance_hook_with_llm(
    words: list[WordTiming],
    clip_start: float,
    clip_end: float,
    fallback_hook: str,
    max_chars: int = 34,
    timeout_sec: float = 5.0,
) -> str:
    """Optional opt-in OpenAI-compatible hook polish (Ollama/DeepSeek/Gemini/OpenAI).

    Active ONLY when both QUIK_CLIP_LLM_BASE_URL and QUIK_CLIP_LLM_MODEL are set.
    Zero external SDK dependencies; silently returns fallback_hook on any error.
    """
    if not llm_configured():
        return fallback_hook

    base_url = os.environ.get("QUIK_CLIP_LLM_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("QUIK_CLIP_LLM_MODEL", "").strip()

    transcript = " ".join(
        w.word.strip() for w in words if w.end > clip_start and w.start < clip_end and w.word.strip()
    ).strip()
    if len(transcript) < 12:
        return fallback_hook

    api_key = os.environ.get("QUIK_CLIP_LLM_API_KEY", "").strip()
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    payload = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "max_tokens": 64,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"Write one punchy uppercase short-form video hook (<= {max_chars} chars, 3-6 words, "
                        "no quotes, no hashtags, no emojis) grounded strictly in the transcript."
                    ),
                },
                {"role": "user", "content": transcript[:1200]},
            ],
        }
    ).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw = _strip_think_blocks(str(data["choices"][0]["message"]["content"])).strip().strip("\"'`")
        if not raw:
            return fallback_hook
        line = raw.splitlines()[0].strip().strip("\"'`").rstrip(".!?,;:")
        if 3 <= len(line) <= max_chars + 4:
            return line[:max_chars].upper()
    except Exception as exc:  # noqa: BLE001
        log_err(f"[warn] enhance_hook_with_llm failed: {exc}")
        return fallback_hook
    return fallback_hook


def _to_finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _compute_audio_z_bins(audio_bins: list[dict[str, float]] | None) -> list[tuple[float, float]]:
    if not audio_bins:
        return []
    dbs = np.array([float(b["db"]) for b in audio_bins if "db" in b], dtype=np.float32)
    med_db, scale_db = _robust_scale(dbs)
    out: list[tuple[float, float]] = []
    for b in audio_bins:
        t = float(b.get("t", 0.0))
        if "z" in b:
            z = float(b["z"])
        elif "db" in b:
            z = (float(b["db"]) - med_db) / scale_db
        else:
            z = 0.0
        out.append((t, z))
    return out


def _compute_chat_z_bins(chat_bins: list[dict[str, float]] | None) -> list[tuple[float, float]]:
    if not chat_bins:
        return []
    counts = [
        float(b["weighted"]) if "weighted" in b else float(b["count"])
        for b in chat_bins
        if "weighted" in b or "count" in b
    ]
    med_c = float(np.median(counts)) if counts else 0.0
    std_c = (float(np.std(counts)) + 1e-6) if counts else 1.0
    out: list[tuple[float, float]] = []
    for b in chat_bins:
        t = float(b.get("t", 0.0))
        if "z" in b:
            z = float(b["z"])
        elif "weighted" in b:
            z = (float(b["weighted"]) - med_c) / std_c
        elif "count" in b:
            z = (float(b["count"]) - med_c) / std_c
        else:
            z = 0.0
        out.append((t, z))
    return out


def _prepare_sorted_bins(
    bins: list[dict[str, float]] | None,
) -> tuple[list[dict[str, float]] | None, list[float] | None]:
    if not bins:
        return None, None
    ts = [float(b.get("t", 0.0)) for b in bins]
    if len(ts) >= 2 and any(ts[i] > ts[i + 1] for i in range(len(ts) - 1)):
        ordered = sorted(bins, key=lambda b: float(b.get("t", 0.0)))
        ts = [float(b.get("t", 0.0)) for b in ordered]
        return ordered, ts
    return bins, ts


def _prepare_sorted_words(
    words: list[WordTiming] | None,
) -> tuple[list[WordTiming] | None, list[float] | None, float]:
    if not words:
        return None, None, 0.0
    starts = [float(w.start) for w in words]
    if len(starts) >= 2 and any(starts[i] > starts[i + 1] for i in range(len(starts) - 1)):
        ordered = sorted(words, key=lambda w: float(w.start))
        starts = [float(w.start) for w in ordered]
    else:
        ordered = words
    max_dur = max((max(0.0, float(w.end) - float(w.start)) for w in ordered), default=0.0)
    return ordered, starts, max_dur


def _compute_score_breakdown(
    start: float,
    end: float,
    audio_bins: list[dict[str, float]] | None,
    chat_bins: list[dict[str, float]] | None,
    words: list[WordTiming] | None,
    hook_keywords: tuple[str, ...] = DetectionConfig.hook_keywords,
    voice_bookmark: bool = False,
    heatmap: list[dict[str, float]] | None = None,
    _audio_z: list[tuple[float, float]] | None = None,
    _chat_z: list[tuple[float, float]] | None = None,
    _audio_ts: list[float] | None = None,
    _chat_ts: list[float] | None = None,
    _word_starts: list[float] | None = None,
    _word_max_dur: float = 0.0,
) -> dict[str, float]:
    """Compute transparent 0-100 virality score breakdown for a clip window."""
    # 1. Audio energy (0-100)
    energy = 0.0
    if audio_bins:
        audio_z = _audio_z if _audio_z is not None else _compute_audio_z_bins(audio_bins)
        n_audio = min(len(audio_bins), len(audio_z))
        if _audio_ts is not None and len(_audio_ts) == len(audio_bins):
            a_lo = bisect_left(_audio_ts, start - 0.5)
            a_hi = min(n_audio, bisect_right(_audio_ts, end + 0.5))
        else:
            a_lo = 0
            a_hi = n_audio
        in_win_az: list[float] = []
        in_win_vr: list[float] = []
        for idx_a in range(a_lo, a_hi):
            b = audio_bins[idx_a]
            t, z = audio_z[idx_a]
            if start - 0.5 <= t <= end + 0.5:
                eff_z = z
                if "voice_ratio" in b:
                    vr = max(0.0, min(1.0, float(b["voice_ratio"])))
                    in_win_vr.append(vr)
                    if eff_z > 0.0:
                        eff_z *= 0.55 + 0.45 * vr
                in_win_az.append(eff_z)
        if in_win_az:
            peak_z = max(0.0, max(in_win_az))
            mean_pos_z = float(np.mean([max(0.0, z) for z in in_win_az]))
            raw_e = 0.65 * min(1.0, peak_z / 3.0) + 0.35 * min(1.0, mean_pos_z / 1.5)
            if in_win_vr and raw_e > 0.0:
                peak_vr = max(in_win_vr)
                raw_e *= 0.80 + 0.20 * peak_vr
            energy = round(max(0.0, min(100.0, raw_e * 100.0)), 1)

    # 2. Chat spike / emote hype (0-100)
    chat = 0.0
    if chat_bins:
        chat_z = _chat_z if _chat_z is not None else _compute_chat_z_bins(chat_bins)
        n_chat = min(len(chat_bins), len(chat_z))
        bin_span = (
            max(1.0, float(chat_bins[1].get("t", 10.0)) - float(chat_bins[0].get("t", 0.0)))
            if len(chat_bins) >= 2
            else 10.0
        )
        if _chat_ts is not None and len(_chat_ts) == len(chat_bins):
            c_lo = bisect_left(_chat_ts, start - bin_span)
            c_hi = min(n_chat, bisect_right(_chat_ts, end + 3.0))
            chat_end_t = (_chat_ts[-1] + bin_span) if _chat_ts else 0.0
        else:
            c_lo = 0
            c_hi = n_chat
            chat_end_t = max((float(b.get("t", 0.0)) for b in chat_bins), default=0.0) + bin_span
        overlap_z: list[float] = []
        overlap_burst_z: list[float] = []
        hype_total = 0
        clip_call_total = 0
        signoff_total = 0
        raw_msg_total = 0
        max_signoff_ratio = 0.0
        max_unique_authors = 0
        has_author_meta = False
        count_total = 0.0
        for idx_c in range(c_lo, c_hi):
            b = chat_bins[idx_c]
            t, z = chat_z[idx_c]
            if t <= end + 3.0 and (t + bin_span) >= start:
                overlap_z.append(max(0.0, z))
                if "burst_z" in b:
                    overlap_burst_z.append(max(0.0, float(b.get("burst_z", 0.0))))
                hype_total += int(b.get("hype_count", 0))
                clip_call_total += int(b.get("clip_calls", 0))
                b_cnt = int(b.get("count", 0))
                raw_msg_total += b_cnt
                if "signoff_count" in b:
                    signoff_total += int(b.get("signoff_count", 0))
                elif "signoff_ratio" in b and b_cnt > 0:
                    signoff_total += int(round(float(b.get("signoff_ratio", 0.0)) * b_cnt))
                if "signoff_ratio" in b:
                    max_signoff_ratio = max(max_signoff_ratio, float(b.get("signoff_ratio", 0.0)))
                if "unique_authors" in b:
                    has_author_meta = True
                    max_unique_authors = max(max_unique_authors, int(b.get("unique_authors", 0)))
                count_total += float(b.get("weighted", b.get("count", 0.0)))
        if overlap_z:
            max_cz = max(overlap_z)
            max_bz = max(overlap_burst_z) if overlap_burst_z else 0.0
            eff_cz = max(max_cz, 0.85 * max_bz)
            eff_signoff_ratio = (
                (signoff_total / raw_msg_total) if raw_msg_total > 0 else max_signoff_ratio
            )
            in_chat_outro = chat_end_t > 0.0 and end >= max(0.0, chat_end_t - 90.0)
            is_signoff_win = eff_signoff_ratio >= 0.45 or (in_chat_outro and eff_signoff_ratio >= 0.25)
            if eff_cz > 0.0 or hype_total > 0 or clip_call_total > 0:
                z_curve = eff_cz / (eff_cz + 3.0)
                hype_part = min(1.0, hype_total / 5.0)
                clip_part = (clip_call_total / (clip_call_total + 2.0)) if clip_call_total > 0 else 0.0
                div_part = (
                    min(1.0, max(0, max_unique_authors - 3) / 7.0)
                    if has_author_meta
                    else 0.0
                )
                raw_c = 0.80 * z_curve + 0.13 * hype_part + 0.04 * clip_part + 0.03 * div_part
                if is_signoff_win:
                    raw_c *= 0.25
                if has_author_meta and max_unique_authors == 1 and count_total > 4.0:
                    raw_c *= 0.45
                chat = round(max(0.0, min(100.0, raw_c * 100.0)), 1)
            elif count_total > 0.0:
                fallback_chat = min(40.0, count_total * 4.0)
                if is_signoff_win:
                    fallback_chat *= 0.25
                chat = round(fallback_chat, 1)

    # 3. Transcript hook strength (0-100)
    hook = 0.0
    if words:
        if _word_starts is not None and len(_word_starts) == len(words):
            w_lo = bisect_left(_word_starts, start - _word_max_dur - 1e-6)
            w_hi = bisect_left(_word_starts, end)
            word_slice = words[w_lo:w_hi]
        else:
            word_slice = words
        in_win_w = [w for w in word_slice if w.end > start and w.start < end and _clean_token(w.word)]
        if in_win_w:
            dur = max(1.0, end - start)
            pace_score = min(1.0, (len(in_win_w) / dur) / 2.5)
            early_words = sum(1 for w in in_win_w if w.start <= start + 5.0)
            early_score = min(1.0, early_words / 6.0)
            clean_tokens = [_clean_token(w.word).lower() for w in in_win_w]
            kw_hits = 0
            for kw in hook_keywords or ():
                kw_tokens = tuple(k for k in (_clean_token(p).lower() for p in kw.split()) if k)
                klen = len(kw_tokens)
                if klen == 0 or klen > len(clean_tokens):
                    continue
                for idx in range(len(clean_tokens) - klen + 1):
                    if tuple(clean_tokens[idx : idx + klen]) == kw_tokens:
                        kw_hits += 1
            kw_score = min(1.0, kw_hits / 2.0)
            raw_h = 0.45 * kw_score + 0.30 * early_score + 0.25 * pace_score
            hook = round(max(0.0, min(100.0, raw_h * 100.0)), 1)

    # 4. Optional YouTube Most-Replayed heatmap score (0-100)
    hm_score: float | None = None
    if heatmap:
        max_hm = max((float(h.get("value", 0.0)) for h in heatmap), default=0.0)
        hm_denom = max_hm if max_hm > 1.0 else 1.0
        peak_hm = 0.0
        for h in heatmap:
            val = float(h.get("value", 0.0))
            if val <= 0.0:
                continue
            if "start" in h and "end" in h:
                if float(h["end"]) >= start and float(h["start"]) <= end:
                    peak_hm = max(peak_hm, val)
            else:
                t_hm = float(h.get("t", -1.0))
                if start - 2.0 <= t_hm <= end + 2.0:
                    peak_hm = max(peak_hm, val)
        hm_score = round(max(0.0, min(100.0, (peak_hm / hm_denom) * 100.0)), 1) if hm_denom > 0.0 else 0.0

    vb_score = 100.0 if voice_bookmark else 0.0
    w_e = 0.35 if audio_bins else 0.0
    w_c = 0.35 if chat_bins else 0.0
    w_h = 0.30 if words else 0.0
    w_hm = 0.35 if hm_score is not None else 0.0
    total_w = w_e + w_c + w_h + w_hm
    base_virality = (
        (w_e * energy + w_c * chat + w_h * hook + w_hm * (hm_score or 0.0)) / total_w
        if total_w > 0.0
        else 0.0
    )
    synergy_bonus = 0.0
    if chat >= 55.0:
        chat_strength = min(1.0, (chat - 55.0) / 45.0)
        if energy >= 50.0:
            energy_strength = min(1.0, (energy - 50.0) / 50.0)
            synergy_bonus += 4.0 + 4.0 * (0.5 * chat_strength + 0.5 * energy_strength)
        if hook >= 50.0:
            hook_strength = min(1.0, (hook - 50.0) / 50.0)
            synergy_bonus += 4.0 + 4.0 * (0.5 * chat_strength + 0.5 * hook_strength)
        synergy_bonus = min(12.0, synergy_bonus)
    base_virality = min(100.0, base_virality + synergy_bonus)
    if voice_bookmark:
        virality = round(max(90.0, min(100.0, 90.0 + 0.10 * base_virality)), 1)
    else:
        virality = round(max(0.0, min(100.0, base_virality)), 1)

    breakdown: dict[str, float] = {
        "virality": virality,
        "energy": energy,
        "hook": hook,
        "chat": chat,
        "voice_bookmark": vb_score,
    }
    if hm_score is not None:
        breakdown["heatmap"] = hm_score
    return breakdown


def detect_voice_bookmarks(
    words: list[WordTiming],
    duration: float,
    trigger_phrases: tuple[str, ...] = CLIP_TRIGGER_PHRASES,
    pre_roll_sec: float = 24.0,
    post_roll_sec: float = 3.5,
    min_duration_sec: float = 15.0,
    max_duration_sec: float = 55.0,
    min_gap_sec: float = 30.0,
    scenes: list[float] | None = None,
    snap_to_sentence: bool = True,
    snap_max_delta: float = 1.0,
    audio_bins: list[dict[str, float]] | None = None,
    chat_bins: list[dict[str, float]] | None = None,
    hook_keywords: tuple[str, ...] = DetectionConfig.hook_keywords,
    max_bookmarks: int | None = None,
) -> list[ClipCandidate]:
    """Detect spoken 'Clip that!' / 'Clip it!' triggers and emit high-priority bookmark candidates."""
    if not words or duration <= 0.0 or not trigger_phrases:
        return []

    merged = merge_subwords(words)
    cleaned: list[tuple[WordTiming, str]] = []
    for w in merged:
        tok = _clean_token(w.word).lower()
        if tok:
            cleaned.append((w, tok))
    if not cleaned:
        return []

    parsed_phrases: list[tuple[str, ...]] = []
    for phrase in trigger_phrases:
        toks = tuple(t for t in (_clean_token(p).lower() for p in phrase.split()) if t)
        if toks:
            parsed_phrases.append(toks)
    if not parsed_phrases:
        return []

    trigger_times: list[float] = []
    n_clean = len(cleaned)
    for idx in range(n_clean):
        for phrase_toks in parsed_phrases:
            plen = len(phrase_toks)
            if idx + plen > n_clean:
                continue
            if tuple(cleaned[j][1] for j in range(idx, idx + plen)) != phrase_toks:
                continue
            # Guard against matching stray words separated by a long silence
            if any(
                (cleaned[j + 1][0].start - cleaned[j][0].end) > 1.5
                for j in range(idx, idx + plen - 1)
            ):
                continue
            trigger_times.append(float(cleaned[idx + plen - 1][0].end))
            break

    if not trigger_times:
        return []

    min_dur = max(1.0, float(min_duration_sec))
    max_dur = max(min_dur, float(max_duration_sec))
    sorted_starts, sorted_ends = _build_boundary_anchors(merged, scenes or [])
    ordered_audio, pre_audio_ts = _prepare_sorted_bins(audio_bins)
    ordered_chat, pre_chat_ts = _prepare_sorted_bins(chat_bins)
    ordered_words, pre_word_starts, pre_word_max_dur = _prepare_sorted_words(merged)
    pre_audio_z = _compute_audio_z_bins(ordered_audio) if ordered_audio else None
    pre_chat_z = _compute_chat_z_bins(ordered_chat) if ordered_chat else None

    bookmarks: list[ClipCandidate] = []
    last_trigger_t: float | None = None
    for t in trigger_times:
        if last_trigger_t is not None and (t - last_trigger_t) < min_gap_sec:
            continue
        raw_start = max(0.0, t - pre_roll_sec)
        raw_end = min(duration, t + post_roll_sec)
        if (raw_end - raw_start) > max_dur:
            raw_start = max(0.0, raw_end - max_dur)
        if (raw_end - raw_start) < min_dur and duration >= min_dur:
            raw_end = min(duration, raw_start + min_dur)
            raw_start = max(0.0, raw_end - min_dur)

        if snap_to_sentence and (sorted_starts or sorted_ends):
            start = max(0.0, _nearest_snap(raw_start, sorted_starts, max_delta=snap_max_delta))
            end = min(duration, max(start + 1.0, _nearest_snap(raw_end, sorted_ends, max_delta=snap_max_delta)))
        else:
            start = round(raw_start, 3)
            end = round(raw_end, 3)

        start, end = _clamp_and_snap_window(
            start=start,
            end=end,
            duration=duration,
            min_dur=min_dur,
            max_dur=max_dur,
            sorted_starts=sorted_starts,
            sorted_ends=sorted_ends,
            merged_words=merged,
            snap_to_sentence=snap_to_sentence,
            snap_max_delta=snap_max_delta,
        )

        if end <= start:
            continue

        last_trigger_t = t
        peak = round(max(start, min(end, t)), 2)
        breakdown = _compute_score_breakdown(
            start=start,
            end=end,
            audio_bins=ordered_audio,
            chat_bins=ordered_chat,
            words=ordered_words,
            hook_keywords=hook_keywords,
            voice_bookmark=True,
            _audio_z=pre_audio_z,
            _chat_z=pre_chat_z,
            _audio_ts=pre_audio_ts,
            _chat_ts=pre_chat_ts,
            _word_starts=pre_word_starts,
            _word_max_dur=pre_word_max_dur,
        )
        bookmarks.append(ClipCandidate(
            start=start,
            end=end,
            peak=peak,
            score=round(breakdown["virality"] / 10.0, 3),
            reason="voice_bookmark",
            score_breakdown=breakdown,
        ))

    if max_bookmarks is not None and max_bookmarks > 0 and len(bookmarks) > max_bookmarks:
        bookmarks.sort(key=lambda c: (-c.score, c.start))
        bookmarks = bookmarks[:max_bookmarks]

    return sorted(bookmarks, key=lambda c: c.start)


def _format_llm_transcript(
    merged_words: list[WordTiming],
    audio_bins: list[dict[str, float]] | None = None,
    chat_bins: list[dict[str, float]] | None = None,
    chat_bin_sec: float = 10.0,
    max_chars: int = 12_000,
) -> str:
    chunks: list[tuple[float, float, str]] = []
    cur_words: list[WordTiming] = []
    cur_start = 0.0
    for w in merged_words:
        tok = w.word.strip()
        if not tok:
            continue
        if cur_words and (w.start - cur_start) >= 6.0:
            chunks.append((cur_start, cur_words[-1].end, " ".join(x.word.strip() for x in cur_words)))
            cur_words = []
        if not cur_words:
            cur_start = w.start
        cur_words.append(w)
    if cur_words:
        chunks.append((cur_start, cur_words[-1].end, " ".join(x.word.strip() for x in cur_words)))
    if not chunks:
        return ""

    audio_z = _compute_audio_z_bins(audio_bins)
    chat_z = _compute_chat_z_bins(chat_bins)
    lines: list[str] = []
    activities: list[float] = []
    for c_start, c_end, text in chunks:
        max_az = max((z for t, z in audio_z if c_start - 0.5 <= t <= c_end + 0.5), default=0.0)
        max_cz = max((z for t, z in chat_z if t <= c_end and (t + chat_bin_sec) >= c_start), default=0.0)
        tags: list[str] = []
        if max_az >= 1.5:
            tags.append("[LOUD]")
        if max_cz >= 1.5:
            tags.append("[CHAT SPIKE]")
        tag_part = f" {' '.join(tags)}" if tags else ""
        lines.append(f"[{c_start:.1f}s]{tag_part} {text}")
        activities.append(max(0.0, max_az) + max(0.0, max_cz) * 1.2 + (0.2 if tags else 0.0))

    full = "\n".join(lines)
    if len(full) <= max_chars:
        return full

    ranked_indices = sorted(range(len(lines)), key=lambda i: (-activities[i], i))
    selected: set[int] = set()
    used_chars = 0
    for idx in ranked_indices:
        for cand in (idx, idx - 1, idx + 1):
            if 0 <= cand < len(lines) and cand not in selected:
                cost = len(lines[cand]) + 5
                if used_chars + cost <= max_chars:
                    selected.add(cand)
                    used_chars += cost
    if not selected:
        return full[:max_chars]

    ordered = sorted(selected)
    out_parts: list[str] = []
    prev_idx = -1
    for idx in ordered:
        if prev_idx >= 0 and idx != prev_idx + 1:
            out_parts.append("...")
        out_parts.append(lines[idx])
        prev_idx = idx
    return "\n".join(out_parts)[:max_chars]


def _parse_llm_clips_json(raw_content: str) -> list[dict[str, Any]] | None:
    text = _strip_think_blocks(raw_content)
    if not text:
        return None
    if "```" in text:
        parts = text.split("```")
        for idx in range(1, len(parts), 2):
            block = parts[idx].strip()
            if block.lower().startswith("json"):
                block = block[4:].strip()
            if block:
                text = block
                break

    parsed: Any = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        for open_ch, close_ch in (("[", "]"), ("{", "}")):
            lo = text.find(open_ch)
            hi = text.rfind(close_ch)
            if 0 <= lo < hi:
                try:
                    parsed = json.loads(text[lo : hi + 1])
                    break
                except json.JSONDecodeError:
                    continue

    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        for key in ("clips", "highlights", "candidates", "segments"):
            val = parsed.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return None


def _find_window_peak(
    start: float,
    end: float,
    audio_bins: list[dict[str, float]] | None,
) -> float:
    if audio_bins:
        in_win = [b for b in audio_bins if start <= float(b.get("t", -1.0)) <= end]
        if in_win:
            best = max(in_win, key=lambda b: float(b.get("db", b.get("z", -999.0))))
            return max(start, min(end, float(best["t"]) + 0.5))
    return 0.5 * (start + end)


def select_highlights_with_llm(
    words: list[WordTiming],
    duration: float,
    clip_len: float = 30.0,
    max_clips: int = 0,
    scenes: list[float] | None = None,
    audio_bins: list[dict[str, float]] | None = None,
    chat_bins: list[dict[str, float]] | None = None,
    detection: DetectionConfig | None = None,
    timeout: float = 25.0,
    candidate_context: list[ClipCandidate] | None = None,
    backfill_candidates: list[ClipCandidate] | None = None,
) -> list[ClipCandidate] | None:
    """Optional OpenAI-compatible LLM story-arc highlight selector.

    Returns None when unconfigured, transcript is too short, or on any HTTP/parse error
    so callers seamlessly fall back to heuristic score_windows().
    """
    if not llm_configured() or len(words) < 15 or duration <= 0:
        return None

    unlimited = int(max_clips) <= 0
    llm_target = 20 if unlimited else int(max_clips)

    cfg = detection or DetectionConfig()
    min_dur = max(1.0, float(cfg.min_duration_sec))
    max_dur = max(min_dur, float(cfg.max_duration_sec))
    target_len = max(min_dur, min(max_dur, float(clip_len)))
    min_gap = max(0.0, float(cfg.min_gap_sec))
    hook_max_chars = int(cfg.hook_max_chars)

    merged_words = merge_subwords(words)
    transcript = _format_llm_transcript(
        merged_words=merged_words,
        audio_bins=audio_bins,
        chat_bins=chat_bins,
        chat_bin_sec=float(cfg.chat_bin_sec),
        max_chars=12_000,
    )
    if not transcript:
        return None

    user_content = transcript
    if candidate_context:
        ctx_lines = ["\nSignal-detected candidate windows (use as hints or refine boundaries):"]
        for cand in candidate_context[: max(8, llm_target * 2)]:
            reason_tag = f", reason={cand.reason}" if cand.reason else ""
            ctx_lines.append(f"- [{cand.start:.1f}s..{cand.end:.1f}s] score={cand.score:.2f}{reason_tag}")
        user_content = f"{transcript}\n" + "\n".join(ctx_lines)

    base_url = os.environ.get("QUIK_CLIP_LLM_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("QUIK_CLIP_LLM_MODEL", "").strip()
    api_key = os.environ.get("QUIK_CLIP_LLM_API_KEY", "").strip()
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"

    count_directive = (
        f"Pick ALL standout viral, funny, clutch, or standalone story-arc clips (up to {llm_target}) from the timestamped transcript. "
        if unlimited
        else f"Pick up to {max_clips} complete, funny, clutch, or standalone story-arc clips from the timestamped transcript. "
    )
    system_prompt = (
        "You are an expert short-form stream/gaming video editor. "
        + count_directive
        + f"Target ~{target_len:.0f}s per clip within [{min_dur:.0f}s, {max_dur:.0f}s] (total duration {duration:.1f}s). "
        "Use [LOUD] and [CHAT SPIKE] annotations as high-energy cues, ensuring each clip has setup and payoff. "
        "Return ONLY a strict JSON array: "
        '[{"start": float, "end": float, "hook": "UPPERCASE 3-6 WORDS", "reason": "brief", "score": 0.0-10.0}]. '
        f"Each hook must be <= {hook_max_chars} chars, uppercase, no quotes, hashtags, or emojis."
    )
    payload = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "max_tokens": max(1200, llm_target * 250),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
    ).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = str(data["choices"][0]["message"]["content"])
    except Exception as exc:  # noqa: BLE001
        log_err(f"[warn] select_highlights_with_llm request failed: {exc}")
        return None

    items = _parse_llm_clips_json(content)
    if not items:
        log_err("[warn] select_highlights_with_llm failed to parse clips JSON from LLM response")
        return None

    sorted_starts, sorted_ends = _build_boundary_anchors(merged_words, scenes or [])
    parsed_candidates: list[tuple[float, float, float, str, str]] = []
    for item in items:
        raw_start = _to_finite_float(item.get("start"))
        raw_end = _to_finite_float(item.get("end"))
        if raw_start is None or raw_end is None:
            continue
        start = max(0.0, min(duration, raw_start))
        end = max(0.0, min(duration, raw_end))
        if end <= start or (end - start) < 1.0:
            continue

        if duration >= min_dur:
            if (end - start) > max_dur:
                end = min(duration, start + max_dur)
            if (end - start) < min_dur:
                end = min(duration, start + min_dur)
                start = max(0.0, end - min_dur)
        elif (end - start) > max_dur:
            end = min(duration, start + max_dur)

        if cfg.snap_to_sentence and (sorted_starts or sorted_ends):
            snap_d = float(cfg.snap_max_delta_sec)
            start = max(0.0, _nearest_snap(start, sorted_starts, max_delta=snap_d))
            end = min(duration, max(start + 1.0, _nearest_snap(end, sorted_ends, max_delta=snap_d)))
            start, end = _clamp_and_snap_window(
                start=start,
                end=end,
                duration=duration,
                min_dur=min_dur,
                max_dur=max_dur,
                sorted_starts=sorted_starts,
                sorted_ends=sorted_ends,
                merged_words=merged_words,
                snap_to_sentence=True,
                snap_max_delta=snap_d,
            )

        start = round(start, 3)
        end = round(end, 3)
        raw_score = _to_finite_float(item.get("score"))
        score = max(0.0, min(10.0, raw_score)) if raw_score is not None else 5.0

        raw_hook = _strip_think_blocks(str(item.get("hook") or "")).strip().strip("\"'`")
        hook_line = raw_hook.splitlines()[0].strip().rstrip(".!?,;:") if raw_hook else ""
        clean_hook = hook_line[:hook_max_chars].upper()
        clean_reason = str(item.get("reason") or "").strip()[:200]
        parsed_candidates.append((start, end, score, clean_hook, clean_reason))

    if not parsed_candidates:
        return None

    parsed_candidates.sort(key=lambda c: (-c[2], c[0]))
    chosen: list[ClipCandidate] = []
    for start, end, score, hook_txt, reason_txt in parsed_candidates:
        if any(not (end + min_gap <= c.start or start >= c.end + min_gap) for c in chosen):
            continue
        peak = _find_window_peak(start, end, audio_bins)
        c_start = round(start, 3)
        c_end = round(end, 3)
        breakdown = _compute_score_breakdown(
            start=c_start,
            end=c_end,
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            words=merged_words,
            hook_keywords=cfg.hook_keywords,
            voice_bookmark=False,
        )
        chosen.append(ClipCandidate(
            start=c_start,
            end=c_end,
            peak=round(peak, 2),
            score=round(score, 3),
            hook=hook_txt,
            reason=reason_txt,
            score_breakdown=breakdown,
        ))
        if not unlimited and len(chosen) >= max_clips:
            break

    if backfill_candidates and (unlimited or len(chosen) < max_clips):
        for fb in sorted(backfill_candidates, key=lambda c: (-c.score, c.start)):
            if not unlimited and len(chosen) >= max_clips:
                break
            if any(not (fb.end + min_gap <= c.start or fb.start >= c.end + min_gap) for c in chosen):
                continue
            chosen.append(fb)

    if not chosen:
        return None
    return sorted(chosen, key=lambda c: c.start)


def _chat_bin_eff_z(b: dict[str, float]) -> float:
    return max(float(b.get("z", 0.0)), 0.85 * float(b.get("burst_z", 0.0)))


def _snap_chat_reaction_window(
    peak_idx: int,
    chat_bins: list[dict[str, float]],
    bin_sec: float,
    duration: float | None,
    clip_len: float,
    pre_roll: float,
    lag: float,
    min_dur: float,
    max_dur: float,
) -> tuple[float, float]:
    """Snap a chat spike window to reaction onset (setup before punchline) and sustained payoff tail."""
    peak_bin = chat_bins[peak_idx]
    peak_t = float(peak_bin.get("t", 0.0))
    eff_bin_sec = max(1.0, float(bin_sec))
    eff_min_dur = max(4.0, float(min_dur))
    eff_max_dur = max(eff_min_dur, float(max_dur))
    eff_clip_len = max(eff_min_dur, min(eff_max_dur, float(clip_len)))

    max_step = eff_bin_sec * 1.5
    has_prev_contig = (
        peak_idx > 0
        and 0.0 < (peak_t - float(chat_bins[peak_idx - 1].get("t", 0.0))) <= max_step
    )
    has_next_contig = (
        peak_idx + 1 < len(chat_bins)
        and 0.0 < (float(chat_bins[peak_idx + 1].get("t", 0.0)) - peak_t) <= max_step
    )
    if not (has_prev_contig or has_next_contig):
        spike_t = max(0.0, peak_t - lag)
        start = max(0.0, spike_t - pre_roll)
        end = start + eff_clip_len
        if duration is not None and duration > 0:
            end = min(duration, end)
            start = max(0.0, end - eff_clip_len)
        return round(start, 3), round(end, 3)

    peak_z = _chat_bin_eff_z(peak_bin)
    elev_thresh = max(1.0, min(1.5, 0.35 * peak_z))

    onset_idx = peak_idx
    steps_back = 0
    while onset_idx > 0 and steps_back < 4:
        cur_t = float(chat_bins[onset_idx].get("t", 0.0))
        prev_t = float(chat_bins[onset_idx - 1].get("t", 0.0))
        if not (0.0 < (cur_t - prev_t) <= max_step):
            break
        if _chat_bin_eff_z(chat_bins[onset_idx - 1]) >= elev_thresh:
            onset_idx -= 1
            steps_back += 1
        else:
            break

    tail_idx = peak_idx
    steps_fwd = 0
    while tail_idx + 1 < len(chat_bins) and steps_fwd < 4:
        cur_t = float(chat_bins[tail_idx].get("t", 0.0))
        next_t = float(chat_bins[tail_idx + 1].get("t", 0.0))
        if not (0.0 < (next_t - cur_t) <= max_step):
            break
        if _chat_bin_eff_z(chat_bins[tail_idx + 1]) >= elev_thresh:
            tail_idx += 1
            steps_fwd += 1
        else:
            break

    onset_t = float(chat_bins[onset_idx].get("t", peak_t))
    tail_t = float(chat_bins[tail_idx].get("t", peak_t))

    if onset_idx < peak_idx or tail_idx > peak_idx:
        setup_lead = (
            min(pre_roll, max(8.0, pre_roll * 0.6))
            if onset_idx < peak_idx
            else pre_roll
        )
        start = max(0.0, onset_t - lag - setup_lead)
        end = max(start + eff_min_dur, tail_t + eff_bin_sec * 0.75)
    else:
        spike_t = max(0.0, peak_t - lag)
        start = max(0.0, spike_t - pre_roll)
        end = max(start + eff_clip_len, peak_t + eff_bin_sec * 0.5)

    eff_dur = float(duration) if (duration is not None and duration > 0.0) else None
    if eff_dur is not None:
        end = min(eff_dur, end)

    if (end - start) > eff_max_dur:
        if peak_t <= start + eff_max_dur - 3.0:
            end = start + eff_max_dur
        else:
            anchor_end = peak_t + eff_bin_sec * 0.75
            if eff_dur is not None:
                anchor_end = min(eff_dur, anchor_end)
            end = min(end, anchor_end) if anchor_end > start + eff_min_dur else (start + eff_max_dur)
            start = max(0.0, end - eff_max_dur)

    if (end - start) < eff_min_dur:
        if eff_dur is not None:
            end = min(eff_dur, start + eff_min_dur)
            start = max(0.0, end - eff_min_dur)
        else:
            end = start + eff_min_dur

    start = max(0.0, start)
    if eff_dur is not None:
        end = min(eff_dur, end)
    return round(start, 3), round(end, 3)


def select_chat_spike_windows(
    chat_bins: list[dict[str, float]],
    duration: float | None = None,
    clip_len: float = 30.0,
    pre_roll: float = 20.0,
    top_k: int | None = None,
    bin_sec: float = 10.0,
    min_gap_sec: float = 30.0,
    chat_reaction_lag_sec: float = 3.0,
    max_clips: int = 0,
    chat_spike_z: float = 1.5,
    min_virality_score: float = 45.0,
    audio_bins: list[dict[str, float]] | None = None,
    words: list[WordTiming] | None = None,
    scenes: list[float] | None = None,
    min_duration_sec: float = 15.0,
    max_duration_sec: float = 55.0,
    snap_to_sentence: bool = True,
) -> list[ClipCandidate]:
    """Pick non-overlapping clips from chat-spike bins with reaction-curve & boundary snapping.

    When max_clips/top_k <= 0 (unlimited), returns all non-overlapping spikes meeting
    z >= chat_spike_z or virality >= min_virality_score.
    """
    if not chat_bins:
        return []
    eff_limit = int(top_k) if top_k is not None else int(max_clips)
    unlimited = eff_limit <= 0
    gap = max(0.0, float(min_gap_sec))
    lag = max(0.0, float(chat_reaction_lag_sec))
    min_z = float(chat_spike_z)
    min_vir = max(0.0, float(min_virality_score))
    eff_min_dur = max(4.0, float(min_duration_sec))
    eff_max_dur = max(eff_min_dur, float(max_duration_sec))

    ordered_bins = sorted(chat_bins, key=lambda b: float(b.get("t", 0.0)))
    pre_chat_ts = [float(b.get("t", 0.0)) for b in ordered_bins]
    pre_chat_z = _compute_chat_z_bins(ordered_bins)
    ordered_audio, pre_audio_ts = _prepare_sorted_bins(audio_bins)
    pre_audio_z = _compute_audio_z_bins(ordered_audio) if ordered_audio else None
    merged_words = merge_subwords(words) if words else []
    ordered_words, pre_word_starts, pre_word_max_dur = _prepare_sorted_words(merged_words or None)
    sorted_starts: list[float] = []
    sorted_ends: list[float] = []
    if snap_to_sentence and (merged_words or scenes):
        sorted_starts, sorted_ends = _build_boundary_anchors(merged_words, scenes or [])

    def _composite_strength(b: dict[str, float]) -> float:
        z_val = float(b.get("z", 0.0))
        burst_z = float(b.get("burst_z", 0.0))
        clip_calls = max(0.0, float(b.get("clip_calls", 0.0)))
        return max(z_val, 0.85 * burst_z) + min(0.4, 0.15 * clip_calls)

    def _rank_key(item: tuple[int, dict[str, float]]) -> tuple[float, float, float]:
        _, b = item
        z_val = float(b.get("z", 0.0))
        weighted = float(b.get("weighted", b.get("count", 0.0)))
        return (_composite_strength(b), weighted, z_val)

    ranked = sorted(enumerate(ordered_bins), key=_rank_key, reverse=True)
    chosen: list[ClipCandidate] = []
    chat_only_mode = ordered_audio is None and not ordered_words
    for idx, b in ranked:
        count = float(b.get("count", 0))
        if count <= 0:
            continue
        eff_z = _chat_bin_eff_z(b)
        if unlimited and chat_only_mode and eff_z < min_z and int(b.get("clip_calls", 0)) < 2:
            continue
        start, end = _snap_chat_reaction_window(
            peak_idx=idx,
            chat_bins=ordered_bins,
            bin_sec=bin_sec,
            duration=duration,
            clip_len=clip_len,
            pre_roll=pre_roll,
            lag=lag,
            min_dur=eff_min_dur,
            max_dur=eff_max_dur,
        )
        if snap_to_sentence and (sorted_starts or sorted_ends):
            start = max(0.0, _nearest_snap(start, sorted_starts, max_delta=1.5))
            snapped_end = max(start + 4.0, _nearest_snap(end, sorted_ends, max_delta=1.5))
            if duration is not None and duration > 0.0:
                eff_dur = float(duration)
                end = min(eff_dur, snapped_end)
            else:
                eff_dur = max(
                    snapped_end,
                    start + eff_min_dur,
                    sorted_ends[-1] if sorted_ends else 0.0,
                    merged_words[-1].end if merged_words else 0.0,
                )
                end = snapped_end
            start, end = _clamp_and_snap_window(
                start=start,
                end=end,
                duration=eff_dur,
                min_dur=eff_min_dur,
                max_dur=eff_max_dur,
                sorted_starts=sorted_starts,
                sorted_ends=sorted_ends,
                merged_words=merged_words,
                snap_to_sentence=True,
                snap_max_delta=1.5,
            )
        if end - start < 4.0:
            continue
        if any(not (end + gap <= c.start or start >= c.end + gap) for c in chosen):
            continue
        c_start = round(start, 3)
        c_end = round(end, 3)
        breakdown = _compute_score_breakdown(
            start=c_start,
            end=c_end,
            audio_bins=ordered_audio,
            chat_bins=ordered_bins,
            words=ordered_words,
            voice_bookmark=False,
            _audio_z=pre_audio_z,
            _chat_z=pre_chat_z,
            _audio_ts=pre_audio_ts,
            _chat_ts=pre_chat_ts,
            _word_starts=pre_word_starts,
            _word_max_dur=pre_word_max_dur,
        )
        if (
            unlimited
            and eff_z < min_z
            and int(b.get("clip_calls", 0)) < 2
            and float(breakdown.get("virality", 0.0)) < min_vir
        ):
            continue
        rank_strength = _composite_strength(b)
        spike_t = max(0.0, float(b["t"]) - lag)
        peak = min(c_end, max(c_start, spike_t + bin_sec * 0.5))
        chosen.append(ClipCandidate(
            start=c_start,
            end=c_end,
            peak=round(peak, 2),
            score=round(rank_strength, 3),
            score_breakdown=breakdown,
        ))
        if not unlimited and len(chosen) >= eff_limit:
            break
    return sorted(chosen, key=lambda c: c.start)


def select_heatmap_peak_windows(
    heatmap: list[dict[str, Any]],
    duration: float,
    top_k: int = 0,
    clip_len: float = 30.0,
    min_gap_sec: float = 45.0,
    min_virality_score: float = 45.0,
) -> list[ClipCandidate]:
    """Select non-overlapping clip windows centered around YouTube Most-Replayed heatmap peaks.

    When top_k <= 0 (unlimited), returns all non-overlapping peaks whose normalized value * 100
    meets min_virality_score (always keeping at least the top 1 peak when heatmap is non-empty).
    """
    if not heatmap or duration <= 0.0:
        return []

    unlimited = int(top_k) <= 0
    min_vir = max(0.0, float(min_virality_score))
    eff_dur = float(duration)
    eff_len = min(eff_dur, max(5.0, float(clip_len)))
    eff_gap = max(0.0, float(min_gap_sec))

    parsed: list[tuple[float, float]] = []
    for item in heatmap:
        if not isinstance(item, dict):
            continue
        try:
            val = float(item.get("value", 0.0))
            if "t" in item:
                t_val = float(item["t"])
            elif "start" in item and "end" in item:
                t_val = 0.5 * (float(item["start"]) + float(item["end"]))
            else:
                continue
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(val) and math.isfinite(t_val)):
            continue
        parsed.append((val, max(0.0, min(eff_dur, t_val))))

    if not parsed:
        return []

    max_val = max(v for v, _ in parsed)
    scale_denom = max_val if max_val > 1.0 else 1.0
    parsed.sort(key=lambda pair: (-pair[0], pair[1]))

    chosen: list[ClipCandidate] = []
    for val, t_peak in parsed:
        if not unlimited and len(chosen) >= top_k:
            break
        norm_val = max(0.0, min(1.0, val / scale_denom)) if scale_denom > 0.0 else 0.0
        hm_pct = round(norm_val * 100.0, 1)
        below_threshold = unlimited and hm_pct < min_vir
        if below_threshold and chosen:
            break
        start = max(0.0, t_peak - 0.55 * eff_len)
        end = min(eff_dur, t_peak + 0.45 * eff_len)
        if (end - start) < eff_len and eff_dur >= eff_len:
            if start <= 1e-6:
                end = min(eff_dur, start + eff_len)
            elif end >= eff_dur - 1e-6:
                start = max(0.0, end - eff_len)
        if end <= start:
            continue
        if any(not (end + eff_gap <= c.start or start >= c.end + eff_gap) for c in chosen):
            continue

        breakdown: dict[str, Any] = {
            "virality": hm_pct,
            "energy": 0.0,
            "hook": 0.0,
            "chat": 0.0,
            "heatmap": hm_pct,
            "voice_bookmark": False,
        }
        chosen.append(ClipCandidate(
            start=round(start, 3),
            end=round(end, 3),
            peak=round(t_peak, 2),
            score=round(hm_pct / 10.0, 3),
            reason="youtube_heatmap",
            score_breakdown=breakdown,
        ))
        if below_threshold:
            break

    return sorted(chosen, key=lambda c: c.start)


def score_windows(
    duration: float,
    scenes: list[float],
    audio_bins: list[dict[str, float]],
    words: list[WordTiming],
    heatmap: list[dict[str, float]] | None = None,
    chat_bins: list[dict[str, float]] | None = None,
    chat_bin_sec: float = 10.0,
    clip_len: float = 30.0,
    top_k: int | None = None,
    detection: DetectionConfig | None = None,
    max_clips: int | None = None,
) -> list[ClipCandidate]:
    """Score timeline windows using configured weights, hook keywords, cooldowns, and padding.

    When effective_top_k <= 0 (unlimited), selects all non-overlapping viral windows meeting
    detection.min_virality_score (plus all voice bookmarks, and at least the top 1 peak if
    duration > 0 and none hit the threshold).
    """
    cfg = detection or DetectionConfig()
    if top_k is not None:
        effective_top_k = int(top_k)
    elif max_clips is not None:
        effective_top_k = int(max_clips)
    else:
        effective_top_k = int(cfg.max_clips)
    unlimited = effective_top_k <= 0
    min_vir = max(0.0, float(getattr(cfg, "min_virality_score", 45.0)))
    min_dur = max(1.0, float(cfg.min_duration_sec))
    max_dur = max(min_dur, float(cfg.max_duration_sec))
    pre_pad = max(0.0, float(cfg.pre_padding_sec))
    post_pad = max(0.0, float(cfg.post_padding_sec))
    min_gap = max(0.0, float(cfg.min_gap_sec))
    w_audio = float(cfg.weights.audio_zscore)
    w_chat = float(cfg.weights.chat_velocity)
    w_hooks = float(cfg.weights.transcript_hooks)

    if duration <= 0.0:
        return []

    if duration <= min_dur:
        merged_short = merge_subwords(words) if words else []
        breakdown = _compute_score_breakdown(
            start=0.0,
            end=round(duration, 3),
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            words=merged_short,
            hook_keywords=cfg.hook_keywords,
            voice_bookmark=False,
            heatmap=heatmap,
        )
        return [ClipCandidate(
            start=0.0,
            end=round(duration, 3),
            peak=round(duration * 0.5, 2),
            score=1.0,
            score_breakdown=breakdown,
        )]

    n_sec = max(1, int(duration))
    scores = np.zeros(n_sec, dtype=np.float32)

    if audio_bins:
        dbs = np.array([b["db"] for b in audio_bins], dtype=np.float32)
        med_db, scale_db = _robust_scale(dbs)
        centroids = np.array([b.get("centroid", 0.0) for b in audio_bins], dtype=np.float32)
        med_cent, scale_cent = _robust_scale(centroids)
        for b in audio_bins:
            idx = min(n_sec - 1, max(0, int(b["t"])))
            z_db = max(0.0, (b["db"] - med_db) / scale_db)
            if "voice_ratio" in b and z_db > 0.0:
                vr = max(0.0, min(1.0, float(b["voice_ratio"])))
                z_db *= 0.55 + 0.45 * vr
            z_cent = max(0.0, (b.get("centroid", 0.0) - med_cent) / scale_cent)
            scores[idx] += w_audio * z_db + float(cfg.centroid_weight) * min(3.0, z_cent)

    for cut in scenes:
        idx = min(n_sec - 1, max(0, int(cut)))
        scores[idx] += float(cfg.scene_weight)

    word_counts = np.zeros(n_sec, dtype=np.int32)
    for w in words:
        idx = min(n_sec - 1, max(0, int(w.start)))
        word_counts[idx] += 1
    scores += np.minimum(word_counts, 4) * (0.40 * w_hooks)

    merged_words = merge_subwords(words)
    if cfg.hook_keywords and merged_words:
        clean_tokens = [_clean_token(w.word).lower() for w in merged_words]
        parsed_kws = [tuple(k.strip().lower().split()) for k in cfg.hook_keywords if k.strip()]
        for kw_tokens in parsed_kws:
            klen = len(kw_tokens)
            if klen == 0 or klen > len(clean_tokens):
                continue
            for i in range(len(clean_tokens) - klen + 1):
                if tuple(clean_tokens[i : i + klen]) == kw_tokens:
                    idx = min(n_sec - 1, max(0, int(merged_words[i].start)))
                    scores[idx] += w_hooks * 4.0

    if heatmap:
        hm_weight = float(cfg.heatmap_weight)
        for h in heatmap:
            val = float(h.get("value", 0.0))
            if val <= 0.0:
                continue
            if "start" in h and "end" in h:
                s_idx = min(n_sec - 1, max(0, int(float(h["start"]))))
                e_idx = min(n_sec - 1, max(s_idx, int(math.ceil(float(h["end"]))) - 1))
                for idx in range(s_idx, e_idx + 1):
                    scores[idx] += hm_weight * val
            else:
                idx = min(n_sec - 1, max(0, int(float(h.get("t", 0.0)))))
                scores[idx] += hm_weight * val

    if chat_bins:
        # Distribute chat spike z/burst_z + sustained-burst + clip_calls across the bin, shifted back for lag
        span = max(1, round(chat_bin_sec))
        ordered_cb = sorted(chat_bins, key=lambda b: float(b.get("t", 0.0)))
        eff_zs = [_chat_bin_eff_z(cb) for cb in ordered_cb]
        for i_cb, cb in enumerate(ordered_cb):
            eff_z = eff_zs[i_cb]
            clip_calls = int(cb.get("clip_calls", 0))
            if eff_z <= 0.0 and clip_calls <= 0:
                continue
            sustained = 0.0
            if eff_z >= 1.2:
                cb_t = float(cb.get("t", 0.0))
                prev_adj = (
                    i_cb > 0
                    and (cb_t - float(ordered_cb[i_cb - 1].get("t", 0.0))) <= chat_bin_sec * 1.5
                    and eff_zs[i_cb - 1] >= 1.2
                )
                next_adj = (
                    i_cb + 1 < len(ordered_cb)
                    and (float(ordered_cb[i_cb + 1].get("t", 0.0)) - cb_t) <= chat_bin_sec * 1.5
                    and eff_zs[i_cb + 1] >= 1.2
                )
                if prev_adj or next_adj:
                    sustained = 0.55 if (prev_adj and next_adj) else 0.35
            clip_boost = min(0.4, 0.15 * clip_calls)
            base_t = max(0, int(float(cb["t"]) - float(cfg.chat_reaction_lag_sec)))
            boost = w_chat * min(5.0, eff_z + sustained + clip_boost)
            for offset_s in range(span):
                idx = min(n_sec - 1, max(0, base_t + offset_s))
                scores[idx] += boost

    # Smooth local 3s spikes, then score full candidate windows (0.65 * mean + 0.35 * peak)
    kernel = np.array([0.25, 0.5, 0.25], dtype=np.float32)
    smoothed = np.convolve(scores, kernel, mode="same")

    target_len = max(min_dur, min(max_dur, float(clip_len)))
    win_sec = max(1, min(n_sec, round(target_len)))
    n_starts = max(1, n_sec - win_sec + 1)
    # Position weights: reward hook (0-20%) and payoff climax (50-85%), penalize cutoff peaks (92-100%)
    pos_norm = np.linspace(0.0, 1.0, win_sec, dtype=np.float32)
    pos_weights = np.ones(win_sec, dtype=np.float32)
    pos_weights[(pos_norm >= 0.0) & (pos_norm <= 0.20)] = 1.05
    pos_weights[(pos_norm >= 0.50) & (pos_norm <= 0.85)] = 1.15
    pos_weights[pos_norm >= 0.92] = 0.70

    win_scores = np.zeros(n_starts, dtype=np.float32)
    for s in range(n_starts):
        w_slice = smoothed[s : s + win_sec]
        weighted_slice = w_slice * pos_weights[: len(w_slice)]
        win_scores[s] = 0.65 * float(np.mean(weighted_slice)) + 0.35 * float(np.max(weighted_slice))

    ranked_starts = np.argsort(-win_scores)
    sorted_starts, sorted_ends = _build_boundary_anchors(merged_words, scenes)
    ordered_audio_bins, pre_audio_ts = _prepare_sorted_bins(audio_bins)
    ordered_chat_bins, pre_chat_ts = _prepare_sorted_bins(chat_bins)
    ordered_words, pre_word_starts, pre_word_max_dur = _prepare_sorted_words(merged_words or None)
    pre_audio_z = _compute_audio_z_bins(ordered_audio_bins)
    pre_chat_z = _compute_chat_z_bins(ordered_chat_bins)
    chosen: list[ClipCandidate] = []

    if getattr(cfg, "voice_bookmarks_enabled", True) and merged_words:
        trigger_phrases = getattr(cfg, "voice_bookmark_phrases", CLIP_TRIGGER_PHRASES)
        bm_pre_roll = float(getattr(cfg, "voice_bookmark_pre_roll_sec", 24.0))
        bm_post_roll = float(getattr(cfg, "voice_bookmark_post_roll_sec", 3.5))
        bm_cap: int | None = None if unlimited else max(1, effective_top_k // 2)
        bookmarks = detect_voice_bookmarks(
            words=merged_words,
            duration=duration,
            trigger_phrases=trigger_phrases,
            pre_roll_sec=bm_pre_roll,
            post_roll_sec=bm_post_roll,
            min_duration_sec=min_dur,
            max_duration_sec=max_dur,
            min_gap_sec=min_gap,
            scenes=scenes,
            snap_to_sentence=cfg.snap_to_sentence,
            snap_max_delta=float(cfg.snap_max_delta_sec),
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            hook_keywords=cfg.hook_keywords,
        )
        bookmarks_ranked = sorted(bookmarks, key=lambda c: (-c.score, c.start))
        for bm in bookmarks_ranked:
            if bm_cap is not None and len(chosen) >= bm_cap:
                break
            if any(not (bm.end + min_gap <= c.start or bm.start >= c.end + min_gap) for c in chosen):
                continue
            chosen.append(bm)

    best_fallback: ClipCandidate | None = None
    for s_idx in ranked_starts:
        if not unlimited and len(chosen) >= effective_top_k:
            break
        if unlimited and float(win_scores[s_idx]) <= 1e-6 and (chosen or best_fallback is not None):
            break
        w_slice = smoothed[s_idx : s_idx + win_sec]
        peak_offset = int(np.argmax(w_slice))
        peak = float(s_idx + peak_offset) + 0.5
        raw_start = max(0.0, float(s_idx) - pre_pad)
        raw_end = min(duration, float(s_idx) + win_sec + post_pad)
        if (raw_end - raw_start) > max_dur:
            raw_end = min(duration, raw_start + max_dur)
        if (raw_end - raw_start) < min_dur and duration >= min_dur:
            raw_end = min(duration, raw_start + min_dur)
            raw_start = max(0.0, raw_end - min_dur)

        snap_d = float(cfg.snap_max_delta_sec)
        if cfg.snap_to_sentence:
            start = _nearest_snap(raw_start, sorted_starts, max_delta=snap_d)
            end = min(duration, max(start + 4.0, _nearest_snap(raw_end, sorted_ends, max_delta=snap_d)))
        else:
            start = round(raw_start, 3)
            end = round(raw_end, 3)

        # Trim leading dead-air (>0.8s before first word in clip) when words are present
        if ordered_words and pre_word_starts is not None:
            w_lo = bisect_left(pre_word_starts, start - pre_word_max_dur - 1e-6)
            w_hi = bisect_left(pre_word_starts, end)
            first_w = next((w for w in ordered_words[w_lo:w_hi] if w.end > start and w.start < end), None)
            if first_w is not None and (first_w.start - start) > 0.8:
                lead_start = max(start, first_w.start - 0.15)
                if lead_start < end - 1.0:
                    prev_dur = min(max_dur, max(min_dur, end - start))
                    start = round(lead_start, 3)
                    if (end - start) < min_dur and duration >= min_dur:
                        end = round(min(duration, start + prev_dur), 3)

        start, end = _clamp_and_snap_window(
            start=start,
            end=end,
            duration=duration,
            min_dur=min_dur,
            max_dur=max_dur,
            sorted_starts=sorted_starts,
            sorted_ends=sorted_ends,
            merged_words=merged_words,
            snap_to_sentence=cfg.snap_to_sentence,
            snap_max_delta=snap_d,
        )

        if any(not (end + min_gap <= c.start or start >= c.end + min_gap) for c in chosen):
            continue
        c_start = round(start, 3)
        c_end = round(end, 3)
        breakdown = _compute_score_breakdown(
            start=c_start,
            end=c_end,
            audio_bins=ordered_audio_bins,
            chat_bins=ordered_chat_bins,
            words=ordered_words,
            hook_keywords=cfg.hook_keywords,
            voice_bookmark=False,
            heatmap=heatmap,
            _audio_z=pre_audio_z,
            _chat_z=pre_chat_z,
            _audio_ts=pre_audio_ts,
            _chat_ts=pre_chat_ts,
            _word_starts=pre_word_starts,
            _word_max_dur=pre_word_max_dur,
        )
        cand = ClipCandidate(
            start=c_start,
            end=c_end,
            peak=round(peak, 2),
            score=round(float(win_scores[s_idx]), 3),
            score_breakdown=breakdown,
        )
        if unlimited:
            if best_fallback is None or (
                float(breakdown.get("virality", 0.0)),
                cand.score,
            ) > (
                float(best_fallback.score_breakdown.get("virality", 0.0)),
                best_fallback.score,
            ):
                best_fallback = cand
            if float(breakdown.get("virality", 0.0)) < min_vir:
                continue
        chosen.append(cand)
        if not unlimited and len(chosen) >= effective_top_k:
            break

    if unlimited and not chosen and best_fallback is not None:
        chosen.append(best_fallback)

    return sorted(chosen, key=lambda c: c.start)
