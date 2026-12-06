"""Highlight window selection and cut/word boundary snapping."""

from __future__ import annotations

import json
import math
import os
import re
import sys
import urllib.request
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
) -> dict[str, float]:
    """Compute transparent 0-100 virality score breakdown for a clip window."""
    # 1. Audio energy (0-100)
    energy = 0.0
    if audio_bins:
        audio_z = _audio_z if _audio_z is not None else _compute_audio_z_bins(audio_bins)
        in_win_az: list[float] = []
        in_win_vr: list[float] = []
        for b, (t, z) in zip(audio_bins, audio_z, strict=False):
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
        bin_span = (
            max(1.0, float(chat_bins[1].get("t", 10.0)) - float(chat_bins[0].get("t", 0.0)))
            if len(chat_bins) >= 2
            else 10.0
        )
        overlap_z: list[float] = []
        hype_total = 0
        count_total = 0.0
        for b, (t, z) in zip(chat_bins, chat_z, strict=False):
            if t <= end + 3.0 and (t + bin_span) >= start:
                overlap_z.append(max(0.0, z))
                hype_total += int(b.get("hype_count", 0))
                count_total += float(b.get("weighted", b.get("count", 0.0)))
        if overlap_z:
            max_cz = max(overlap_z)
            if max_cz > 0.0 or hype_total > 0:
                raw_c = 0.85 * min(1.0, max_cz / 3.5) + 0.15 * min(1.0, hype_total / 5.0)
                chat = round(max(0.0, min(100.0, raw_c * 100.0)), 1)
            elif count_total > 0.0:
                chat = round(min(40.0, count_total * 4.0), 1)

    # 3. Transcript hook strength (0-100)
    hook = 0.0
    if words:
        in_win_w = [w for w in words if w.end > start and w.start < end and _clean_token(w.word)]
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
    if voice_bookmark:
        virality = round(max(90.0, min(100.0, 0.55 * vb_score + 0.45 * base_virality)), 1)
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
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            words=merged,
            hook_keywords=hook_keywords,
            voice_bookmark=True,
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
) -> list[ClipCandidate]:
    """Pick non-overlapping clips from chat-spike bins, starting pre_roll before each spike.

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
    pre_chat_z = _compute_chat_z_bins(chat_bins)
    ranked = sorted(
        chat_bins,
        key=lambda b: (float(b.get("weighted", b.get("count", 0))), float(b.get("z", 0.0))),
        reverse=True,
    )
    chosen: list[ClipCandidate] = []
    for b in ranked:
        count = float(b.get("count", 0))
        if count <= 0:
            continue
        spike_t = max(0.0, float(b["t"]) - lag)
        start = max(0.0, spike_t - pre_roll)
        end = start + clip_len
        if duration is not None and duration > 0:
            end = min(duration, end)
            start = max(0.0, end - clip_len)
        if end - start < 4.0:
            continue
        if any(not (end + gap <= c.start or start >= c.end + gap) for c in chosen):
            continue
        c_start = round(start, 3)
        c_end = round(end, 3)
        breakdown = _compute_score_breakdown(
            start=c_start,
            end=c_end,
            audio_bins=None,
            chat_bins=chat_bins,
            words=None,
            voice_bookmark=False,
            _chat_z=pre_chat_z,
        )
        if unlimited and float(b.get("z", 0.0)) < min_z and float(breakdown.get("virality", 0.0)) < min_vir:
            continue
        peak = min(c_end, max(c_start, spike_t + bin_sec * 0.5))
        chosen.append(ClipCandidate(
            start=c_start,
            end=c_end,
            peak=round(peak, 2),
            score=round(breakdown["virality"] / 10.0, 3),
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
        # Distribute 10s chat spike z-score across the bin, shifted slightly back for reaction lag
        span = max(1, round(chat_bin_sec))
        for cb in chat_bins:
            z_val = float(cb.get("z", 0.0))
            if z_val <= 0.0:
                continue
            base_t = max(0, int(float(cb["t"]) - float(cfg.chat_reaction_lag_sec)))
            boost = w_chat * min(4.0, z_val)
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
    pre_audio_z = _compute_audio_z_bins(audio_bins)
    pre_chat_z = _compute_chat_z_bins(chat_bins)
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
        if merged_words:
            first_w = next((w for w in merged_words if w.end > start and w.start < end), None)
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
            audio_bins=audio_bins,
            chat_bins=chat_bins,
            words=merged_words,
            hook_keywords=cfg.hook_keywords,
            voice_bookmark=False,
            heatmap=heatmap,
            _audio_z=pre_audio_z,
            _chat_z=pre_chat_z,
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
