"""Highlight window selection and cut/word boundary snapping."""

from __future__ import annotations

import json
import os
import urllib.request
from dataclasses import dataclass

import numpy as np

from .config import DetectionConfig
from .signals import WordTiming, merge_subwords


@dataclass(frozen=True)
class ClipCandidate:
    start: float
    end: float
    peak: float
    score: float


def _nearest_snap(target: float, anchors: list[float], max_delta: float = 0.8) -> float:
    best = target
    best_dist = max_delta
    for a in anchors:
        dist = abs(a - target)
        if dist < best_dist:
            best = a
            best_dist = dist
    return round(best, 3)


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
            db_map[int(b["t"])] = float(b["db"])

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
    base_url = os.environ.get("QUIK_CLIP_LLM_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("QUIK_CLIP_LLM_MODEL", "").strip()
    if not base_url or not model:
        return fallback_hook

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
            "max_tokens": 24,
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
        raw = str(data["choices"][0]["message"]["content"]).strip().strip("\"'`")
        line = raw.splitlines()[0].strip().rstrip(".!?,;:")
        if 3 <= len(line) <= max_chars + 4:
            return line[:max_chars].upper()
    except Exception:  # noqa: BLE001
        return fallback_hook
    return fallback_hook


def select_chat_spike_windows(
    chat_bins: list[dict[str, float]],
    duration: float | None = None,
    clip_len: float = 30.0,
    pre_roll: float = 20.0,
    top_k: int = 12,
    bin_sec: float = 10.0,
) -> list[ClipCandidate]:
    """Pick non-overlapping clips from 10s chat-spike bins, starting pre_roll (20s) before each spike."""
    if not chat_bins:
        return []
    ranked = sorted(
        chat_bins,
        key=lambda b: (float(b.get("count", 0)), float(b.get("z", 0.0))),
        reverse=True,
    )
    chosen: list[ClipCandidate] = []
    for b in ranked:
        count = float(b.get("count", 0))
        z = float(b.get("z", 0.0))
        if count <= 0:
            continue
        spike_t = float(b["t"])
        start = max(0.0, spike_t - pre_roll)
        end = start + clip_len
        if duration is not None and duration > 0:
            end = min(duration, end)
            start = max(0.0, end - clip_len)
        if end - start < 4.0:
            continue
        if any(not (end <= c.start or start >= c.end) for c in chosen):
            continue
        chosen.append(ClipCandidate(
            start=round(start, 3),
            end=round(end, 3),
            peak=round(spike_t + bin_sec * 0.5, 2),
            score=round(z if z > 0 else count, 3),
        ))
        if len(chosen) >= top_k:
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
) -> list[ClipCandidate]:
    """Score timeline windows using configured weights, hook keywords, cooldowns, and padding."""
    cfg = detection or DetectionConfig()
    effective_top_k = top_k if top_k is not None else cfg.max_clips
    min_dur = max(1.0, float(cfg.min_duration_sec))
    max_dur = max(min_dur, float(cfg.max_duration_sec))
    pre_pad = max(0.0, float(cfg.pre_padding_sec))
    post_pad = max(0.0, float(cfg.post_padding_sec))
    min_gap = max(0.0, float(cfg.min_gap_sec))
    w_audio = float(cfg.weights.audio_zscore)
    w_chat = float(cfg.weights.chat_velocity)
    w_hooks = float(cfg.weights.transcript_hooks)

    if duration <= min_dur:
        return [ClipCandidate(start=0.0, end=round(duration, 3), peak=round(duration * 0.5, 2), score=1.0)]

    n_sec = max(1, int(duration))
    scores = np.zeros(n_sec, dtype=np.float32)

    if audio_bins:
        dbs = np.array([b["db"] for b in audio_bins], dtype=np.float32)
        med_db = float(np.median(dbs))
        std_db = float(np.std(dbs)) + 1e-6
        centroids = np.array([b.get("centroid", 0.0) for b in audio_bins], dtype=np.float32)
        med_cent = float(np.median(centroids))
        std_cent = float(np.std(centroids)) + 1e-6
        for b in audio_bins:
            idx = min(n_sec - 1, int(b["t"]))
            z_db = max(0.0, (b["db"] - med_db) / std_db)
            z_cent = max(0.0, (b.get("centroid", 0.0) - med_cent) / std_cent)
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
        for h in heatmap:
            idx = min(n_sec - 1, max(0, int(h["t"])))
            scores[idx] += float(cfg.heatmap_weight) * float(h["value"])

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
                idx = min(n_sec - 1, base_t + offset_s)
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
    start_anchors = set(scenes)
    end_anchors = set(scenes)
    for idx_w, w in enumerate(merged_words):
        prev_w = merged_words[idx_w - 1] if idx_w > 0 else None
        next_w = merged_words[idx_w + 1] if idx_w + 1 < len(merged_words) else None
        if prev_w is None or (w.start - prev_w.end) >= 0.30 or prev_w.word.rstrip("\"')").endswith((".", "?", "!")):
            start_anchors.add(w.start)
        if next_w is None or (next_w.start - w.end) >= 0.30 or w.word.rstrip("\"')").endswith((".", "?", "!")):
            end_anchors.add(w.end)
    sorted_starts = sorted(start_anchors)
    sorted_ends = sorted(end_anchors)
    chosen: list[ClipCandidate] = []
    for s_idx in ranked_starts:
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

        if cfg.snap_to_sentence:
            snap_d = float(cfg.snap_max_delta_sec)
            start = _nearest_snap(raw_start, sorted_starts, max_delta=snap_d)
            end = min(duration, max(start + 4.0, _nearest_snap(raw_end, sorted_ends, max_delta=snap_d)))
        else:
            start = round(raw_start, 3)
            end = round(raw_end, 3)

        if (end - start) > max_dur:
            end = round(start + max_dur, 3)
        if (end - start) < min_dur and duration >= min_dur:
            end = round(min(duration, start + min_dur), 3)
            start = round(max(0.0, end - min_dur), 3)

        if any(not (end + min_gap <= c.start or start >= c.end + min_gap) for c in chosen):
            continue
        chosen.append(ClipCandidate(
            start=round(start, 3),
            end=round(end, 3),
            peak=round(peak, 2),
            score=round(float(win_scores[s_idx]), 3),
        ))
        if len(chosen) >= effective_top_k:
            break

    return sorted(chosen, key=lambda c: c.start)
