"""Clip polish utilities: SubRip (.srt) export, optional LLM low-confidence proofreading, and silence jump-cutting."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .selector import _strip_think_blocks, llm_configured
from .signals import WordTiming, has_audio_stream, merge_subwords, probe_video

_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


def _fmt_srt_time(sec: float) -> str:
    """Format seconds as SubRip timestamp HH:MM:SS,mmm."""
    total_ms = max(0, round(float(sec) * 1000.0))
    total_sec, ms = divmod(total_ms, 1000)
    total_min, s = divmod(total_sec, 60)
    h, m = divmod(total_min, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _clean_srt_word(text: str) -> str:
    return " ".join(text.replace("\r", " ").replace("\n", " ").split())


def _group_srt_cues(
    words: Sequence[WordTiming],
    *,
    max_words: int = 3,
    max_gap_sec: float = 0.6,
) -> list[list[WordTiming]]:
    """Group clip-relative words into natural subtitle cues."""
    eff_max = max(1, int(max_words))
    eff_gap = max(0.0, float(max_gap_sec))
    cues: list[list[WordTiming]] = []
    cur: list[WordTiming] = []
    for w in words:
        if cur:
            gap = w.start - cur[-1].end
            prev_sentence_end = cur[-1].word.rstrip("\"')").endswith((".", "?", "!"))
            if len(cur) >= eff_max or gap > eff_gap or prev_sentence_end:
                cues.append(cur)
                cur = []
        cur.append(w)
    if cur:
        cues.append(cur)
    return cues


def write_srt_captions(
    words: Sequence[WordTiming],
    clip_start: float,
    clip_end: float,
    srt_path: Path,
    *,
    max_words: int = 3,
    max_gap_sec: float = 0.6,
) -> Path:
    """Export clip-relative SubRip (.srt) captions for words overlapping [clip_start, clip_end]."""
    srt_path.parent.mkdir(parents=True, exist_ok=True)
    clip_dur = max(0.0, float(clip_end) - float(clip_start))
    if not words or clip_dur <= 0.0:
        srt_path.write_text("", encoding="utf-8")
        return srt_path

    merged = merge_subwords(list(words))
    shifted: list[WordTiming] = []
    for w in merged:
        if w.end <= clip_start or w.start >= clip_end:
            continue
        clean = _clean_srt_word(w.word)
        if not clean:
            continue
        ws = max(0.0, min(clip_dur, float(w.start) - float(clip_start)))
        we = max(0.0, min(clip_dur, float(w.end) - float(clip_start)))
        if we <= ws:
            continue
        shifted.append(WordTiming(start=ws, end=we, word=clean, prob=w.prob))

    if not shifted:
        srt_path.write_text("", encoding="utf-8")
        return srt_path

    blocks: list[str] = []
    cue_idx = 1
    prev_end_ms = 0
    for chunk in _group_srt_cues(shifted, max_words=max_words, max_gap_sec=max_gap_sec):
        c_start = chunk[0].start
        c_end = chunk[-1].end
        start_ms = max(prev_end_ms, round(c_start * 1000.0))
        end_ms = round(c_end * 1000.0)
        if end_ms <= start_ms:
            continue
        text = " ".join(w.word for w in chunk)
        blocks.append(
            f"{cue_idx}\n"
            f"{_fmt_srt_time(start_ms / 1000.0)} --> {_fmt_srt_time(end_ms / 1000.0)}\n"
            f"{text}\n\n"
        )
        prev_end_ms = end_ms
        cue_idx += 1

    srt_path.write_text("".join(blocks), encoding="utf-8")
    return srt_path


def _parse_llm_json_object(raw_content: str) -> dict[str, Any] | None:
    """Extract a JSON object from an LLM response (tolerating <think> blocks and code fences)."""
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
        lo = text.find("{")
        hi = text.rfind("}")
        if 0 <= lo < hi:
            try:
                parsed = json.loads(text[lo : hi + 1])
            except json.JSONDecodeError:
                return None

    return parsed if isinstance(parsed, dict) else None


def _is_valid_word_replacement(value: Any) -> str | None:
    """Validate a single corrected token/phrase from LLM proofreading."""
    if not isinstance(value, str):
        return None
    if "\n" in value or "\r" in value:
        return None
    cleaned = " ".join(value.strip().split())
    if not cleaned or len(cleaned) > 48:
        return None
    tokens = cleaned.split()
    if len(tokens) > 3:
        return None
    # Reject multi-sentence garbage (sentence-ending punctuation before the final token)
    if any(tok.rstrip("\"')").endswith((".", "?", "!")) for tok in tokens[:-1]):
        return None
    return cleaned


def proofread_low_confidence_words(
    words: Sequence[WordTiming],
    *,
    low_conf_threshold: float = 0.75,
    hotwords: Sequence[str] = (),
    timeout_sec: float = 12.0,
) -> list[WordTiming]:
    """Optionally proofread low-confidence Whisper words via an OpenAI-compatible LLM.

    Returns list(words) unchanged with zero HTTP calls when no words fall below
    low_conf_threshold or when llm_configured() is False. Fails silently on any
    network, timeout, or JSON error.
    """
    word_list = list(words)
    if not word_list:
        return []

    flagged_indices = [i for i, w in enumerate(word_list) if float(w.prob) < low_conf_threshold]
    if not flagged_indices or not llm_configured():
        return word_list

    base_url = os.environ.get("QUIK_CLIP_LLM_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("QUIK_CLIP_LLM_MODEL", "").strip()
    api_key = os.environ.get("QUIK_CLIP_LLM_API_KEY", "").strip()
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"

    clean_hotwords = [h.strip() for h in hotwords if isinstance(h, str) and h.strip()][:40]
    user_payload = json.dumps(
        {
            "words": [[i, w.word] for i, w in enumerate(word_list)],
            "flagged_indices": flagged_indices,
            "hotwords": clean_hotwords,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    system_prompt = (
        "You proofread Whisper speech transcripts. "
        "Inspect ONLY indices listed in flagged_indices using context and hotwords. "
        "Fix misspelled or garbled proper nouns, names, game terms, or slang without adding or deleting words. "
        'Return ONLY a JSON object mapping string index to corrected word string (e.g. {"3": "Valorant"}), '
        "or {} if no corrections are needed."
    )

    req_body = json.dumps(
        {
            "model": model,
            "temperature": 0.0,
            "max_tokens": max(256, len(flagged_indices) * 24),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ],
        }
    ).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        req = urllib.request.Request(endpoint, data=req_body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_content = str(data["choices"][0]["message"]["content"])
        corrections = _parse_llm_json_object(raw_content)
        if not corrections:
            return word_list
    except Exception:  # noqa: BLE001
        return word_list

    flagged_set = set(flagged_indices)
    out = list(word_list)
    for raw_key, raw_val in corrections.items():
        try:
            idx = int(str(raw_key).strip())
        except ValueError:
            continue
        if idx not in flagged_set or not (0 <= idx < len(out)):
            continue
        cleaned = _is_valid_word_replacement(raw_val)
        if cleaned is None:
            continue
        orig = out[idx]
        if cleaned == orig.word:
            continue
        out[idx] = WordTiming(
            start=orig.start,
            end=orig.end,
            word=cleaned,
            prob=round(max(float(orig.prob), 0.85), 3),
        )
    return out


def _merge_intervals(
    intervals: Sequence[tuple[float, float]],
    *,
    max_gap: float = 0.0,
) -> list[tuple[float, float]]:
    """Sort and merge intervals separated by strictly less than max_gap (or touching when max_gap == 0)."""
    valid = sorted((float(s), float(e)) for s, e in intervals if float(e) > float(s))
    if not valid:
        return []
    merged: list[tuple[float, float]] = [valid[0]]
    for s, e in valid[1:]:
        prev_s, prev_e = merged[-1]
        should_merge = (s <= prev_e) if max_gap <= 0.0 else ((s - prev_e) < max_gap)
        if should_merge:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def _detect_silence_intervals(
    video_path: Path,
    start: float,
    duration: float,
    min_silence_sec: float,
) -> list[tuple[float, float]]:
    """Run FFmpeg silencedetect on [start, start + duration] and return clip-relative silence spans."""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-ss", f"{max(0.0, float(start)):.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vn",
        "-af", f"asetpts=PTS-STARTPTS,silencedetect=noise=-32dB:d={min_silence_sec:.2f}",
        "-f", "null", "-",
    ]
    res = subprocess.run(
        cmd,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    if res.returncode != 0 or not res.stderr:
        return []

    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in res.stderr.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            cur_start = max(0.0, min(duration, float(m_start.group(1))))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end:
            s_end = max(0.0, min(duration, float(m_end.group(1))))
            s_start = cur_start if cur_start is not None else 0.0
            if s_end > s_start:
                silences.append((s_start, s_end))
            cur_start = None
    if cur_start is not None and duration > cur_start:
        silences.append((cur_start, duration))
    return _merge_intervals(silences)


def plan_speech_keep_segments(
    video_path: Path,
    start: float,
    duration: float,
    *,
    words: Sequence[WordTiming] | None = None,
    min_silence_sec: float = 0.7,
    pad_sec: float = 0.12,
    min_keep_ratio: float = 0.40,
) -> list[tuple[float, float]]:
    """Plan clip-relative [start, end] speech segments to keep after removing dead-air silences."""
    dur = float(duration)
    if dur <= 0.0:
        return []
    noop = [(0.0, round(dur, 3))]

    eff_min_silence = max(0.05, float(min_silence_sec))
    eff_pad = max(0.0, float(pad_sec))
    eff_min_keep = max(0.0, min(1.0, float(min_keep_ratio)))

    try:
        if not video_path.exists() or not has_audio_stream(video_path):
            return noop
        silences = _detect_silence_intervals(video_path, start=start, duration=dur, min_silence_sec=eff_min_silence)
    except (OSError, subprocess.SubprocessError, ValueError):
        return noop

    if not silences:
        return noop

    # Complement of detected silences inside [0.0, dur]
    speech_spans: list[tuple[float, float]] = []
    cursor = 0.0
    for s0, s1 in silences:
        if s0 > cursor:
            speech_spans.append((cursor, s0))
        cursor = max(cursor, s1)
    if cursor < dur:
        speech_spans.append((cursor, dur))

    # Union with Whisper word intervals so quiet spoken words are never clipped
    if words:
        for w in words:
            ws = max(0.0, min(dur, float(w.start) - float(start)))
            we = max(0.0, min(dur, float(w.end) - float(start)))
            if we > ws:
                speech_spans.append((ws, we))

    unioned = _merge_intervals(speech_spans)
    if not unioned:
        return noop

    padded = [
        (max(0.0, s - eff_pad), min(dur, e + eff_pad))
        for s, e in unioned
    ]
    merged = _merge_intervals(padded, max_gap=eff_min_silence)
    if not merged:
        return noop

    kept_total = sum(e - s for s, e in merged)
    if kept_total < dur * eff_min_keep:
        return noop
    if len(merged) == 1 and (merged[0][1] - merged[0][0]) >= (dur - 0.15):
        return noop

    out = [(round(s, 3), round(e, 3)) for s, e in merged if round(e, 3) > round(s, 3)]
    return out or noop


def remap_words_for_keep_segments(
    words: Sequence[WordTiming],
    clip_start: float,
    keep_segments: Sequence[tuple[float, float]],
) -> list[WordTiming]:
    """Remap words from source timeline onto the concatenated post-jump-cut timeline (new clip_start = 0.0)."""
    if not words or not keep_segments:
        return []

    valid_segs = sorted((float(s), float(e)) for s, e in keep_segments if float(e) > float(s))
    if not valid_segs:
        return []

    seg_offsets: list[tuple[float, float, float]] = []
    out_cursor = 0.0
    for ks, ke in valid_segs:
        seg_offsets.append((ks, ke, out_cursor))
        out_cursor += ke - ks

    remapped: list[WordTiming] = []
    for w in words:
        ws = float(w.start) - float(clip_start)
        we = float(w.end) - float(clip_start)
        if we <= ws:
            continue

        mapped_start: float | None = None
        mapped_end: float | None = None
        for ks, ke, out_off in seg_offsets:
            ov_s = max(ws, ks)
            ov_e = min(we, ke)
            if ov_e <= ov_s:
                continue
            ms = out_off + (ov_s - ks)
            me = out_off + (ov_e - ks)
            mapped_start = ms if mapped_start is None else min(mapped_start, ms)
            mapped_end = me if mapped_end is None else max(mapped_end, me)

        if mapped_start is None or mapped_end is None:
            continue
        rs = round(mapped_start, 3)
        re_ = round(mapped_end, 3)
        if re_ <= rs:
            continue
        remapped.append(WordTiming(start=rs, end=re_, word=w.word, prob=w.prob))

    return remapped


def trim_source_segment(
    video_path: Path,
    start: float,
    keep_segments: Sequence[tuple[float, float]],
    output_path: Path,
    *,
    fps: int = 30,
) -> tuple[Path, float]:
    """Single-pass FFmpeg jump-cut trim & concat of keep_segments into a fast high-quality intermediate."""
    valid_segs = [(float(s), float(e)) for s, e in keep_segments if float(e) > float(s)]
    if not valid_segs:
        raise ValueError("keep_segments must contain at least one positive-duration segment")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    eff_fps = max(1, int(fps))
    has_audio = has_audio_stream(video_path)
    k = len(valid_segs)
    max_end = max(e for _, e in valid_segs)

    filter_parts: list[str] = []
    if k == 1:
        s0, e0 = valid_segs[0]
        filter_parts.append(
            f"[0:v]setpts=PTS-STARTPTS,trim=start={s0:.3f}:end={e0:.3f},setpts=PTS-STARTPTS[outv]"
        )
        if has_audio:
            filter_parts.append(
                f"[0:a]asetpts=PTS-STARTPTS,atrim=start={s0:.3f}:end={e0:.3f},asetpts=PTS-STARTPTS[outa]"
            )
    else:
        v_splits = "".join(f"[vs{i}]" for i in range(k))
        filter_parts.append(f"[0:v]setpts=PTS-STARTPTS,split={k}{v_splits}")
        for i, (s, e) in enumerate(valid_segs):
            filter_parts.append(
                f"[vs{i}]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]"
            )
        if has_audio:
            a_splits = "".join(f"[as{i}]" for i in range(k))
            filter_parts.append(f"[0:a]asetpts=PTS-STARTPTS,asplit={k}{a_splits}")
            for i, (s, e) in enumerate(valid_segs):
                filter_parts.append(
                    f"[as{i}]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]"
                )
            concat_in = "".join(f"[v{i}][a{i}]" for i in range(k))
            filter_parts.append(f"{concat_in}concat=n={k}:v=1:a=1[outv][outa]")
        else:
            concat_in = "".join(f"[v{i}]" for i in range(k))
            filter_parts.append(f"{concat_in}concat=n={k}:v=1:a=0[outv]")

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, float(start)):.3f}",
        "-t", f"{max_end + 0.5:.3f}",
        "-i", str(video_path),
        "-filter_complex", ";".join(filter_parts),
        "-map", "[outv]",
        "-r", str(eff_fps),
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
        "-pix_fmt", "yuv420p",
    ]
    if has_audio:
        cmd.extend(["-map", "[outa]", "-c:a", "aac", "-b:a", "192k"])
    else:
        cmd.append("-an")
    cmd.extend(["-movflags", "+faststart", str(output_path)])

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    expected_dur = sum(e - s for s, e in valid_segs)
    try:
        probed = probe_video(output_path).duration
        actual_dur = probed if probed > 0.0 else expected_dur
    except (OSError, subprocess.SubprocessError, ValueError):
        actual_dur = expected_dur

    return output_path, round(float(actual_dur), 3)
