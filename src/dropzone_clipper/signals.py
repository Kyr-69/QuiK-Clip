"""Signal extraction: ffprobe, audio RMS/spectral spikes, PySceneDetect, faster-whisper, yt-dlp heatmap."""

from __future__ import annotations

import gc
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import numpy as np
from scenedetect import SceneManager, open_video
from scenedetect.detectors import AdaptiveDetector

from .config import AsrConfig, DetectionConfig
from .hw import resolve_whisper_device
from .resume import load_stamp, record_stage, source_fingerprint, stage_hash, stamp_matches


@dataclass(frozen=True)
class VideoMeta:
    width: int
    height: int
    fps: float
    duration: float


@dataclass(frozen=True)
class WordTiming:
    start: float
    end: float
    word: str
    prob: float = 1.0


def _parse_fps(rate_str: Any) -> float | None:
    if not rate_str or not isinstance(rate_str, str):
        return None
    parts = rate_str.split("/")
    try:
        if len(parts) == 2:
            num, den = float(parts[0]), float(parts[1])
            if den <= 0.0:
                return None
            fps = num / den
        elif len(parts) == 1:
            fps = float(parts[0])
        else:
            return None
    except ValueError:
        return None
    return fps if 0.0 < fps <= 240.0 else None


def probe_video(video_path: Path) -> VideoMeta:
    """Probe video dimensions, fps, and duration via ffprobe (falls back to audio-only duration)."""
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True)
    data = json.loads(out)
    fmt = data.get("format") or {}
    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if vstream is None:
        try:
            duration = float(fmt.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        return VideoMeta(width=0, height=0, fps=0.0, duration=duration)
    fps = _parse_fps(vstream.get("avg_frame_rate")) or _parse_fps(vstream.get("r_frame_rate")) or 60.0
    raw_dur = vstream.get("duration") or fmt.get("duration") or 0.0
    try:
        duration = float(raw_dur)
    except (TypeError, ValueError):
        duration = 0.0
    return VideoMeta(
        width=int(vstream.get("width") or 0),
        height=int(vstream.get("height") or 0),
        fps=fps,
        duration=duration,
    )


def has_audio_stream(media_path: Path) -> bool:
    """Return True if media_path contains at least one audio stream."""
    cmd = [
        "ffprobe", "-v", "quiet", "-select_streams", "a",
        "-show_entries", "stream=codec_type", "-of", "json", str(media_path),
    ]
    out = subprocess.check_output(cmd, text=True)
    data = json.loads(out)
    return bool(data.get("streams"))


def probe_url_duration(url: str, timeout: int = 15) -> float | None:
    """Probe remote media duration (seconds) via yt-dlp without downloading; returns None on failure."""
    try:
        res = subprocess.run(
            ["yt-dlp", "--no-playlist", "--print", "duration", url],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0:
            return None
        for line in res.stdout.splitlines():
            val = line.strip()
            if not val or val == "NA":
                continue
            return float(val)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None
    return None


def _parse_heatmap_items(raw: Any, lag_shift_sec: float = 4.0) -> list[dict[str, float]]:
    """Normalize raw yt-dlp heatmap buckets into lag-shifted [{t, start, end, value}] records."""
    if not isinstance(raw, list):
        return []
    shifted: list[dict[str, float]] = []
    for item in raw:
        if not isinstance(item, dict) or "start_time" not in item or "end_time" not in item:
            continue
        try:
            raw_start = float(item["start_time"])
            raw_end = float(item["end_time"])
            val = float(item.get("value", 0.0))
        except (TypeError, ValueError):
            continue
        start_time = max(0.0, round(raw_start - lag_shift_sec, 2))
        end_time = max(start_time, round(raw_end - lag_shift_sec, 2))
        t_mid = max(0.0, round((raw_start + raw_end) * 0.5 - lag_shift_sec, 2))
        shifted.append({
            "t": t_mid,
            "start": start_time,
            "end": end_time,
            "value": val,
        })
    return shifted


def probe_url_metadata(
    url: str,
    *,
    lag_shift_sec: float = 4.0,
    timeout: int = 45,
) -> dict[str, Any]:
    """Probe lightweight URL metadata (duration, heatmap, live_chat availability, title/tags) without downloading."""
    try:
        res = subprocess.run(
            ["yt-dlp", "--no-playlist", "--dump-single-json", url],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        data = json.loads(res.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}

    raw_dur = data.get("duration")
    try:
        duration = float(raw_dur) if raw_dur is not None else 0.0
    except (TypeError, ValueError):
        duration = 0.0

    subs = data.get("subtitles")
    auto_subs = data.get("automatic_captions")
    has_live_chat = bool(
        (isinstance(subs, dict) and "live_chat" in subs)
        or (isinstance(auto_subs, dict) and "live_chat" in auto_subs)
    )
    raw_tags = data.get("tags")
    tags = [str(t) for t in raw_tags if isinstance(t, str)] if isinstance(raw_tags, list) else []

    return {
        "id": str(data.get("id") or ""),
        "title": str(data.get("title") or ""),
        "channel": str(data.get("channel") or data.get("uploader") or ""),
        "uploader": str(data.get("uploader") or data.get("channel") or ""),
        "extractor_key": str(data.get("extractor_key") or data.get("extractor") or ""),
        "url": str(data.get("webpage_url") or url or ""),
        "duration": duration,
        "heatmap": _parse_heatmap_items(data.get("heatmap"), lag_shift_sec=lag_shift_sec),
        "has_live_chat": has_live_chat,
        "tags": tags,
    }


def extract_audio_wav(video_path: Path, wav_path: Path, *, preprocess_speech: bool = False) -> Path:
    """Extract 16kHz mono PCM WAV for ASR and audio peak analysis."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000",
    ]
    if preprocess_speech:
        cmd.extend(["-af", "highpass=f=85,lowpass=f=7500"])
    cmd.extend(["-c:a", "pcm_s16le", str(wav_path)])
    subprocess.run(
        cmd,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return wav_path


def detect_scenes(
    video_path: Path,
    min_scene_len: int = 30,
    threshold: float = 3.0,
    min_scene_len_sec: float | None = None,
    downscale: int = 4,
) -> list[float]:
    """Detect hard scene cuts using PySceneDetect AdaptiveDetector."""
    video = open_video(str(video_path))
    fps = float(getattr(video, "frame_rate", 0.0) or 0.0)
    if min_scene_len_sec is not None and min_scene_len_sec > 0.0:
        eff_min_len = max(1, round(min_scene_len_sec * (fps if fps > 0.0 else 30.0)))
    elif fps > 0.0:
        eff_min_len = max(1, round(min_scene_len * (fps / 30.0)))
    else:
        eff_min_len = max(1, int(min_scene_len))

    manager = SceneManager()
    if downscale > 1 and hasattr(manager, "downscale"):
        try:
            manager.auto_downscale = False
            manager.downscale = int(downscale)
        except Exception:  # noqa: BLE001
            pass
    manager.add_detector(AdaptiveDetector(adaptive_threshold=threshold, min_scene_len=eff_min_len))
    try:
        manager.detect_scenes(video, show_progress=False, frame_skip=0)
    except TypeError:
        manager.detect_scenes(video, show_progress=False)
    scene_list = manager.get_scene_list()
    cuts = [float(start.get_seconds()) for start, _ in scene_list[1:]]
    return cuts


def _load_wav_float32(wav_path: Path) -> tuple[np.ndarray, int]:
    """Load 16kHz mono PCM16 WAV as float32 [-1, 1] array + sample rate (avoids PyAV metadata_errors mismatch)."""
    with wave.open(str(wav_path), "rb") as wf:
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, rate


def compute_voice_activity_bins(
    audio: np.ndarray,
    sample_rate: int,
    bin_sec: float = 1.0,
) -> list[float]:
    """Compute per-bin human speech ratio (0.0..1.0) via Silero VAD ONNX with speech-band fallback."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0 or sample_rate <= 0:
        return []
    step = max(1, int(sample_rate * bin_sec))
    bin_ranges = [
        (idx, min(samples.size, idx + step))
        for idx in range(0, samples.size, step)
        if min(samples.size, idx + step) - idx >= step // 4
    ]
    if not bin_ranges:
        return []

    try:
        from faster_whisper.vad import get_speech_timestamps

        if sample_rate == 16000:
            vad_audio = samples
            scale = 1.0
        else:
            target_len = max(1, int(round(samples.size * 16000.0 / float(sample_rate))))
            x_old = np.linspace(0.0, 1.0, samples.size, dtype=np.float32)
            x_new = np.linspace(0.0, 1.0, target_len, dtype=np.float32)
            vad_audio = np.interp(x_new, x_old, samples).astype(np.float32)
            scale = float(sample_rate) / 16000.0

        segments = get_speech_timestamps(vad_audio, sampling_rate=16000)
        spans = [
            (float(seg["start"]) * scale, float(seg["end"]) * scale)
            for seg in segments
            if seg.get("end", 0) > seg.get("start", 0)
        ]
        ratios: list[float] = []
        for b_start, b_end in bin_ranges:
            b_len = float(max(1, b_end - b_start))
            overlap = 0.0
            for s_start, s_end in spans:
                if s_end <= b_start:
                    continue
                if s_start >= b_end:
                    break
                overlap += max(0.0, min(float(b_end), s_end) - max(float(b_start), s_start))
            ratios.append(max(0.0, min(1.0, overlap / b_len)))
        return ratios
    except Exception:  # noqa: BLE001
        pass

    # Fallback: 300-3400Hz speech-band energy ratio vs full-band power
    ratios = []
    for b_start, b_end in bin_ranges:
        chunk = samples[b_start:b_end]
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms < 1e-4:
            ratios.append(0.0)
            continue
        spec = np.abs(np.fft.rfft(chunk))
        power = spec ** 2
        total_pow = float(np.sum(power))
        if total_pow <= 1e-12:
            ratios.append(0.0)
            continue
        freqs = np.fft.rfftfreq(chunk.size, d=1.0 / float(sample_rate))
        speech_mask = (freqs >= 300.0) & (freqs <= 3400.0)
        ratio = float(np.sum(power[speech_mask])) / total_pow
        ratios.append(max(0.0, min(1.0, ratio)))
    return ratios


def compute_audio_bins(wav_path: Path, bin_sec: float = 1.0) -> list[dict[str, float]]:
    """Compute per-second RMS dBFS, spectral centroid, and Silero VAD voice ratio from 16kHz mono WAV."""
    samples, rate = _load_wav_float32(wav_path)
    voice_ratios = compute_voice_activity_bins(samples, rate, bin_sec=bin_sec)
    step = max(1, int(rate * bin_sec))
    bins: list[dict[str, float]] = []
    bin_idx = 0
    for idx in range(0, len(samples), step):
        chunk = samples[idx : idx + step]
        if len(chunk) < step // 4:
            continue
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        db = max(-60.0, 20.0 * math.log10(rms + 1e-9))
        spec = np.abs(np.fft.rfft(chunk))
        freqs = np.fft.rfftfreq(len(chunk), d=1.0 / rate)
        centroid = float(np.sum(freqs * spec) / (np.sum(spec) + 1e-9))
        vr = voice_ratios[bin_idx] if bin_idx < len(voice_ratios) else 0.0
        bin_idx += 1
        bins.append({
            "t": round(idx / rate, 2),
            "db": round(db, 2),
            "centroid": round(centroid, 1),
            "voice_ratio": round(float(vr), 3),
        })
    return bins


_OCR_UI_STOPWORDS: frozenset[str] = frozenset({
    "back", "gift", "view", "none", "shop", "menu", "live", "more", "next",
    "play", "stop", "exit", "time", "game", "chat", "code", "free", "part",
    "your", "this", "that", "with", "from", "will", "item", "bundle", "career",
    "compete", "about", "support", "creator", "v-bucks", "vbucks", "local",
    "accept", "decline", "party", "join", "request", "quests", "locker",
    "passes", "discover", "settings", "friends", "online", "offline", "ready",
    "cancel", "select", "equip", "equipped", "purchase", "owned", "limited",
    "open", "close", "save", "load", "skip", "send", "like", "want", "wants",
    "would", "even", "give", "money", "sucks", "aint", "getting", "shouldve",
    "been", "named", "skin", "have", "just", "what", "when", "where", "here",
    "there", "they", "them", "their", "very", "much", "some", "only", "over",
    "into", "also", "then", "than", "were", "such", "make", "take", "come",
    "know", "good", "well", "look", "wait", "true", "false", "null", "auto",
    "high", "medium", "normal", "default", "custom", "video", "audio", "stream",
    "clips", "clip", "watch", "follow", "subscribe", "share", "official",
})

_COMMON_CHAT_STOPWORDS: frozenset[str] = _OCR_UI_STOPWORDS | frozenset({
    "about", "after", "again", "still", "never", "always", "really", "actually",
    "literally", "brooo", "lmaoo", "lmaooo", "crazy", "insane", "funny", "going",
    "gonna", "wanna", "gotta", "think", "right", "wrong", "please", "thank",
    "thanks", "sorry", "hello", "world", "people", "someone", "everyone",
    "nothing", "something", "anything", "everything", "because", "before",
    "between", "through", "during", "without", "within", "around", "under",
    "maybe", "never", "first", "second", "third", "could", "should", "might",
    "being", "doing", "saying", "talking", "playing", "watching", "looking",
    "trying", "getting", "making", "taking", "coming", "going", "having",
})

_TINY_STOPWORDS: frozenset[str] = frozenset({
    "a", "an", "am", "as", "at", "be", "by", "do", "go", "he", "hi", "if",
    "in", "is", "it", "me", "my", "no", "of", "oh", "ok", "on", "or", "so",
    "to", "uh", "um", "up", "us", "we", "yo",
    "and", "are", "but", "can", "did", "for", "get", "got", "had", "has",
    "her", "hey", "him", "his", "how", "its", "let", "man", "not", "now",
    "off", "one", "our", "out", "put", "saw", "say", "see", "she", "the",
    "too", "try", "two", "was", "way", "who", "why", "yes", "yet", "you",
    "lets", "let's", "with", "this", "that", "from", "have", "deal", "into",
    "they", "them", "then", "than", "just", "like", "what", "when", "your",
    "dont", "don't", "cant", "can't", "wont", "won't", "aint", "ain't",
    "bro", "bruh", "chat", "guys", "yeah", "wait", "hold", "here", "there",
})

_OCR_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9'/_-]{2,}[A-Za-z0-9]")
_REPEAT_CHAR_RE = re.compile(r"(.)\1{3,}", re.IGNORECASE)
_EDGE_PUNCT_RE = re.compile(r"^([^\w]*)(.*?)([^\w]*)$")


def _casing_rank(token: str) -> int:
    """Rank token casing quality: CamelCase (3) > TitleCase (2) > ALLCAPS (1) > other (0)."""
    letters = [c for c in token if c.isalpha()]
    if not letters:
        return 0
    has_upper = any(c.isupper() for c in letters)
    has_lower = any(c.islower() for c in letters)
    if has_upper and has_lower:
        if any(c.isupper() for c in letters[1:]):
            return 3  # CamelCase / mixed proper noun (IShowFlip, IShowSpeed, YouTube)
        if letters[0].isupper():
            return 2  # TitleCase
        return 2
    if has_upper:
        return 1  # ALLCAPS
    return 0


def _pick_best_casing(existing: str, candidate: str) -> str:
    if _casing_rank(candidate) > _casing_rank(existing):
        return candidate
    return existing


def _clean_ocr_token(raw: str) -> str | None:
    tok = raw.strip("'/_-")
    if "/" in tok:
        parts = [p for p in tok.split("/") if p]
        if len(parts) == 2 and all(p.isalpha() and len(p) >= 2 for p in parts):
            tok = "".join(parts)
        else:
            return None
    tok = tok.strip("'_-")
    if len(tok) < 4 or len(tok) > 32:
        return None
    alpha_cnt = sum(1 for c in tok if c.isalpha())
    if alpha_cnt < 3 or (alpha_cnt / len(tok)) < 0.6:
        return None
    if _REPEAT_CHAR_RE.search(tok):
        return None
    low = tok.lower()
    if low in _OCR_UI_STOPWORDS:
        return None
    return tok


def extract_screen_vocab(
    video_path: Path,
    start: float = 0.0,
    duration: float | None = None,
    max_frames: int = 4,
) -> list[str]:
    """Sample frames evenly and run tesseract --psm 11 to harvest HUD/screen proper nouns."""
    if max_frames <= 0 or not video_path.exists() or video_path.suffix.lower() == ".wav":
        return []
    if not shutil.which("tesseract"):
        return []
    try:
        import cv2
    except ImportError:
        return []

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        return []

    best_form: dict[str, str] = {}
    counts: Counter[str] = Counter()
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        total_dur = (frame_count / fps) if (fps > 0.0 and frame_count > 0) else 0.0
        eff_start = max(0.0, float(start))
        if duration is not None and duration > 0.0:
            eff_end = min(total_dur, eff_start + float(duration)) if total_dur > 0.0 else eff_start + float(duration)
        else:
            eff_end = total_dur
        if eff_end <= eff_start:
            return []

        timestamps = [
            eff_start + (eff_end - eff_start) * ((i + 0.5) / float(max_frames))
            for i in range(max_frames)
        ]
        for ts in timestamps:
            if fps > 0.0 and frame_count > 0:
                f_idx = min(max(0, int(round(ts * fps))), frame_count - 1)
                cap.set(cv2.CAP_PROP_POS_FRAMES, f_idx)
            else:
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            ok_enc, buf = cv2.imencode(".png", frame)
            if not ok_enc:
                continue
            try:
                res = subprocess.run(
                    ["tesseract", "stdin", "stdout", "--psm", "11"],
                    input=buf.tobytes(),
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
            except (subprocess.TimeoutExpired, OSError):
                continue
            if res.returncode != 0 or not res.stdout:
                continue
            text = res.stdout.decode("utf-8", errors="ignore")
            frame_seen: set[str] = set()
            for raw_tok in _OCR_TOKEN_RE.findall(text):
                cleaned = _clean_ocr_token(raw_tok)
                if cleaned is None:
                    continue
                # Prefer CamelCase / ALLCAPS / TitleCase HUD tokens over lowercase chat/sentence words
                if _casing_rank(cleaned) == 0:
                    continue
                key = cleaned.lower()
                best_form[key] = _pick_best_casing(best_form[key], cleaned) if key in best_form else cleaned
                if key not in frame_seen:
                    counts[key] += 1
                    frame_seen.add(key)
    finally:
        cap.release()

    ranked = sorted(
        best_form.keys(),
        key=lambda k: (-_casing_rank(best_form[k]), -counts[k], -len(best_form[k]), k),
    )
    return [best_form[k] for k in ranked]


def _extract_metadata_terms(info_json: Path | None) -> list[str]:
    if info_json is None or not info_json.exists():
        return []
    try:
        data = json.loads(info_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []

    raw_texts: list[str] = []
    for key in ("uploader", "channel", "title"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            raw_texts.append(val.strip())
    tags = data.get("tags")
    if isinstance(tags, list):
        for tag in tags:
            if isinstance(tag, str) and tag.strip():
                raw_texts.append(tag.strip())

    terms: dict[str, str] = {}
    for text in raw_texts:
        # Keep short clean single-token channel/tag names directly
        if " " not in text and 4 <= len(text) <= 32 and any(c.isalpha() for c in text):
            cleaned = _clean_ocr_token(text)
            if cleaned is not None:
                k = cleaned.lower()
                terms[k] = _pick_best_casing(terms[k], cleaned) if k in terms else cleaned
        for raw_tok in _OCR_TOKEN_RE.findall(text):
            cleaned = _clean_ocr_token(raw_tok)
            if cleaned is None or cleaned.lower() in _COMMON_CHAT_STOPWORDS:
                continue
            if _casing_rank(cleaned) == 0 and len(cleaned) < 6:
                continue
            k = cleaned.lower()
            terms[k] = _pick_best_casing(terms[k], cleaned) if k in terms else cleaned
    return list(terms.values())


def _extract_chat_glossary_terms(chat_messages: list[dict[str, Any]] | None) -> list[str]:
    if not chat_messages:
        return []
    counts: Counter[str] = Counter()
    best_form: dict[str, str] = {}
    for msg in chat_messages:
        if not isinstance(msg, dict):
            continue
        author = str(msg.get("author", "") or "").strip().lower()
        text = str(msg.get("text", "") or "")
        if author in BOT_AUTHORS or not text or text.strip().startswith("!"):
            continue
        for raw_tok in _OCR_TOKEN_RE.findall(text):
            tok = raw_tok.strip("'/_-")
            if "/" in tok or len(tok) < 5 or len(tok) > 32:
                continue
            if not any(c.isalpha() for c in tok) or _REPEAT_CHAR_RE.search(tok):
                continue
            low = tok.lower()
            if low in _COMMON_CHAT_STOPWORDS or low in _HYPE_WORD_TOKENS:
                continue
            counts[low] += 1
            best_form[low] = _pick_best_casing(best_form[low], tok) if low in best_form else tok

    repeated = [k for k, cnt in counts.items() if cnt >= 2]
    repeated.sort(key=lambda k: (-counts[k], -_casing_rank(best_form[k]), k))
    return [best_form[k] for k in repeated]


def harvest_asr_glossary(
    video_path: Path | None = None,
    *,
    info_json: Path | None = None,
    chat_messages: list[dict[str, Any]] | None = None,
    extra_hotwords: Sequence[str] = (),
    ocr_vocab: bool = True,
    start: float = 0.0,
    duration: float | None = None,
) -> list[str]:
    """Harvest deduplicated ASR glossary (extra hotwords + metadata + chat + screen OCR), capped at 40 terms."""
    best_form: dict[str, str] = {}
    priority: dict[str, int] = {}

    def _add(term: str, prio: int) -> None:
        cleaned = term.strip()
        if len(cleaned) < 2 or len(cleaned) > 40:
            return
        key = cleaned.lower()
        if key not in best_form:
            best_form[key] = cleaned
            priority[key] = prio
        else:
            best_form[key] = _pick_best_casing(best_form[key], cleaned)
            if prio < priority[key]:
                priority[key] = prio

    for hw in extra_hotwords:
        if isinstance(hw, str):
            _add(hw, 0)

    for term in _extract_metadata_terms(info_json):
        _add(term, 1)

    if ocr_vocab and video_path is not None and video_path.suffix.lower() != ".wav":
        for term in extract_screen_vocab(video_path, start=start, duration=duration):
            _add(term, 2)

    for term in _extract_chat_glossary_terms(chat_messages):
        _add(term, 3)

    ordered = sorted(
        best_form.keys(),
        key=lambda k: (priority[k], -_casing_rank(best_form[k]), -len(best_form[k]), k),
    )
    return [best_form[k] for k in ordered[:40]]


def _alpha_norm(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


def _phonetic_key(text: str) -> str:
    """Lightweight consonant/phonetic skeleton for proper-noun fuzzy matching (e.g. isoflip == ishowflip)."""
    s = "".join(c for c in text.lower() if c.isalpha())
    if not s:
        return ""
    s = s.replace("ph", "f").replace("sh", "s").replace("ch", "s").replace("zh", "s")
    s = s.replace("ck", "k").replace("qu", "k").replace("c", "k").replace("q", "k")
    s = s.replace("x", "ks").replace("z", "s")
    # Preserve leading vowel/consonant, drop interior vowels and weak glides (h/w)
    out = [s[0]]
    for ch in s[1:]:
        if ch in "aeiouyhw":
            continue
        if ch != out[-1]:
            out.append(ch)
    return "".join(out)


def _split_edge_punct(word: str) -> tuple[str, str, str]:
    m = _EDGE_PUNCT_RE.match(word)
    if not m:
        return "", word, ""
    return m.group(1), m.group(2), m.group(3)


def _best_glossary_match(
    cand_norm: str,
    entries: list[tuple[str, str, str, int]],
    *,
    is_bigram: bool,
    has_tiny_stopword: bool,
) -> str | None:
    if len(cand_norm) < 5:
        return None
    cand_phon = _phonetic_key(cand_norm)
    best_term: str | None = None
    best_rank: tuple[float, float, int] = (0.0, 0.0, -1)

    for term, g_norm, g_phon, case_rank in entries:
        if cand_norm == g_norm:
            rank = (2.0, 1.0, case_rank)
            if rank > best_rank:
                best_rank = rank
                best_term = term
            continue

        min_len = min(len(cand_norm), len(g_norm))
        max_len = max(len(cand_norm), len(g_norm))
        if max_len - min_len > max(3, int(len(g_norm) * 0.4)) or (min_len / float(max_len)) < 0.65:
            continue
        # Shared prefix or 2-char suffix guard to prevent unrelated matches
        if cand_norm[0] != g_norm[0] and cand_norm[-2:] != g_norm[-2:]:
            continue

        seq_sim = SequenceMatcher(None, cand_norm, g_norm).ratio()
        if seq_sim < 0.68:
            continue
        phon_sim = SequenceMatcher(None, cand_phon, g_phon).ratio() if (cand_phon and g_phon) else 0.0
        blended = 0.55 * seq_sim + 0.45 * phon_sim

        if len(g_norm) < 6 and seq_sim < 0.85:
            continue
        if is_bigram and has_tiny_stopword:
            if not (blended >= 0.84 or (phon_sim == 1.0 and seq_sim >= 0.78)):
                continue
        elif blended < 0.78:
            continue

        rank = (blended, seq_sim, case_rank)
        if rank > best_rank:
            best_rank = rank
            best_term = term

    return best_term


def correct_transcript_words(
    words: list[WordTiming],
    glossary: Sequence[str],
) -> list[WordTiming]:
    """Post-ASR phonetic/fuzzy proper-noun fixer using harvested glossary terms (2-word bigrams + single words)."""
    if not words or not glossary:
        return list(words)

    dedup: dict[str, str] = {}
    for raw in glossary:
        if not isinstance(raw, str):
            continue
        term = raw.strip()
        g_norm = _alpha_norm(term)
        if len(g_norm) < 5:
            continue
        if g_norm in _TINY_STOPWORDS or (g_norm in _OCR_UI_STOPWORDS and _casing_rank(term) < 3):
            continue
        dedup[g_norm] = _pick_best_casing(dedup[g_norm], term) if g_norm in dedup else term

    if not dedup:
        return list(words)

    entries: list[tuple[str, str, str, int]] = [
        (term, g_norm, _phonetic_key(g_norm), _casing_rank(term))
        for g_norm, term in dedup.items()
    ]
    entries.sort(key=lambda e: (-e[3], -len(e[1]), e[1]))

    out: list[WordTiming] = []
    n = len(words)
    i = 0
    while i < n:
        w1 = words[i]
        lead1, core1, trail1 = _split_edge_punct(w1.word)
        core1_low = core1.lower()

        # 1. Check 2-word consecutive bigram merge first (e.g. "ISO" + "FLIP!" -> "IShowFlip!")
        if i + 1 < n and not any(ch in trail1 for ch in ".?!"):
            w2 = words[i + 1]
            if (w2.start - w1.end) <= 0.35:
                lead2, core2, trail2 = _split_edge_punct(w2.word)
                if core1 and core2 and not lead2:
                    joined_norm = _alpha_norm(core1 + core2)
                    core2_low = core2.lower()
                    has_tiny = (core1_low in _TINY_STOPWORDS) or (core2_low in _TINY_STOPWORDS)
                    # Extra guard: never merge two tiny stopwords unless exact normalized match
                    both_tiny = (core1_low in _TINY_STOPWORDS) and (core2_low in _TINY_STOPWORDS)
                    match = (
                        dedup.get(joined_norm)
                        if both_tiny
                        else _best_glossary_match(
                            joined_norm,
                            entries,
                            is_bigram=True,
                            has_tiny_stopword=has_tiny,
                        )
                    )
                    if match is not None:
                        out.append(WordTiming(
                            start=w1.start,
                            end=max(w1.end, w2.end),
                            word=f"{lead1}{match}{trail2}",
                            prob=round(min(w1.prob, w2.prob), 3),
                        ))
                        i += 2
                        continue

        # 2. Single-word phonetic/fuzzy fix
        if core1 and core1_low not in _TINY_STOPWORDS:
            single_norm = _alpha_norm(core1)
            match = _best_glossary_match(
                single_norm,
                entries,
                is_bigram=False,
                has_tiny_stopword=False,
            )
            if match is not None and match != core1:
                out.append(WordTiming(
                    start=w1.start,
                    end=w1.end,
                    word=f"{lead1}{match}{trail1}",
                    prob=w1.prob,
                ))
                i += 1
                continue

        out.append(w1)
        i += 1

    return out


def merge_subwords(words: list[WordTiming]) -> list[WordTiming]:
    """Merge apostrophe/hyphen continuation tokens (e.g. 'y' + ''all.') into whole words."""
    merged: list[WordTiming] = []
    for w in words:
        if (
            merged
            and w.word.startswith(("'", "’", "-"))
            and (w.start - merged[-1].end) <= 0.15
        ):
            prev = merged[-1]
            merged[-1] = WordTiming(
                start=prev.start,
                end=max(prev.end, w.end),
                word=prev.word + w.word,
                prob=round(min(prev.prob, w.prob), 3),
            )
        else:
            merged.append(w)
    return merged


def transcribe_audio(
    wav_path: Path,
    model_size: str = "large-v3-turbo",
    device: str = "cuda",
    compute_type: str = "int8_float16",
    vad_filter: bool = True,
    no_speech_threshold: float = 0.6,
    avg_logprob_min: float = -0.8,
    asr_config: AsrConfig | None = None,
    hotwords: Sequence[str] = (),
    initial_prompt: str | None = None,
) -> list[WordTiming]:
    """Run faster-whisper with Silero VAD, hotword biasing, and glossary post-correction, then free VRAM."""
    from faster_whisper import WhisperModel

    if asr_config is not None:
        if not asr_config.enabled:
            return []
        model_size = asr_config.model
        device = asr_config.device
        compute_type = asr_config.compute_type
        vad_filter = asr_config.vad_filter
        no_speech_threshold = asr_config.no_speech_threshold
        avg_logprob_min = asr_config.avg_logprob_min

    device, compute_type = resolve_whisper_device(device, compute_type)
    clean_hotwords = [h.strip() for h in hotwords if isinstance(h, str) and h.strip()]

    audio_np, _ = _load_wav_float32(wav_path)
    words: list[WordTiming] = []
    model = None

    def _run_transcribe(active_model: Any) -> list[Any]:
        kwargs: dict[str, Any] = {
            "word_timestamps": True,
            "vad_filter": vad_filter,
            "no_speech_threshold": no_speech_threshold,
            "condition_on_previous_text": False,
        }
        if clean_hotwords:
            kwargs["hotwords"] = " ".join(clean_hotwords[:30])
            if initial_prompt is None:
                kwargs["initial_prompt"] = ", ".join(clean_hotwords[:20])
        if initial_prompt is not None:
            kwargs["initial_prompt"] = initial_prompt

        try:
            from faster_whisper import BatchedInferencePipeline

            batched = BatchedInferencePipeline(model=active_model)
            segments_iter, _ = batched.transcribe(audio_np, batch_size=8, **kwargs)
            return list(segments_iter)
        except (ImportError, TypeError):
            pass

        try:
            segments_iter, _ = active_model.transcribe(audio_np, **kwargs)
            return list(segments_iter)
        except TypeError:
            fallback_kwargs = dict(kwargs)
            if "hotwords" in fallback_kwargs:
                fallback_kwargs.pop("hotwords", None)
                try:
                    segments_iter, _ = active_model.transcribe(audio_np, **fallback_kwargs)
                    return list(segments_iter)
                except TypeError:
                    pass
            fallback_kwargs.pop("initial_prompt", None)
            segments_iter, _ = active_model.transcribe(audio_np, **fallback_kwargs)
            return list(segments_iter)

    try:
        try:
            model = WhisperModel(model_size, device=device, compute_type=compute_type)
            segments = _run_transcribe(model)
        except RuntimeError as exc:
            if device == "cuda" and ("libcublas" in str(exc) or "cublas" in str(exc).lower() or "cuda" in str(exc).lower()):
                if model is not None:
                    del model
                    model = None
                gc.collect()
                model = WhisperModel(model_size, device="cpu", compute_type="int8")
                segments = _run_transcribe(model)
            else:
                raise
        for seg in segments:
            if getattr(seg, "no_speech_prob", 0.0) > no_speech_threshold:
                continue
            if getattr(seg, "avg_logprob", 0.0) < avg_logprob_min:
                continue
            for w in seg.words or []:
                raw_text = w.word
                text = raw_text.strip()
                if not text:
                    continue
                w_start = round(float(w.start), 3)
                w_end = round(float(w.end), 3)
                w_prob = round(float(w.probability), 3)
                if (
                    words
                    and not raw_text.startswith((" ", "\t", "\n"))
                    and (w_start - words[-1].end) <= 0.15
                ):
                    prev = words[-1]
                    words[-1] = WordTiming(
                        start=prev.start,
                        end=max(prev.end, w_end),
                        word=prev.word + text,
                        prob=round(min(prev.prob, w_prob), 3),
                    )
                else:
                    words.append(WordTiming(
                        start=w_start,
                        end=w_end,
                        word=text,
                        prob=w_prob,
                    ))
    finally:
        if model is not None:
            del model
        gc.collect()
    merged = merge_subwords(words)
    if clean_hotwords:
        merged = correct_transcript_words(merged, clean_hotwords)
    return merged


def load_yt_heatmap(info_json_path: Path, lag_shift_sec: float = 4.0) -> list[dict[str, float]]:
    """Load yt-dlp heatmap and shift peaks backward to compensate for viewer reaction lag."""
    if not info_json_path.exists():
        return []
    data: dict[str, Any] = json.loads(info_json_path.read_text(encoding="utf-8"))
    return _parse_heatmap_items(data.get("heatmap"), lag_shift_sec=lag_shift_sec)


def find_chat_file(source: Path, explicit_chat: str = "") -> Path | None:
    """Resolve an explicit --chat path or auto-discover a sibling Twitch/yt-dlp chat JSON."""
    if explicit_chat:
        p = Path(explicit_chat)
        if not p.exists():
            raise FileNotFoundError(f"Chat file not found: {p}")
        return p
    candidates = [
        source.with_suffix(".chat.json"),
        source.with_suffix(".live_chat.json"),
        source.with_name(f"{source.stem}_chat.json"),
        source.with_name(f"{source.stem}.live_chat.json"),
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def find_twitch_downloader_cli() -> str | None:
    """Locate TwitchDownloaderCLI binary via QUIK_CLIP_TWITCH_CLI env var or PATH."""
    env_bin = os.environ.get("QUIK_CLIP_TWITCH_CLI", "").strip()
    if env_bin:
        if Path(env_bin).is_file():
            return env_bin
        resolved = shutil.which(env_bin)
        if resolved:
            return resolved
    for name in ("TwitchDownloaderCLI", "twitchdownloadercli", "TwitchDownloaderCLI.exe"):
        resolved = shutil.which(name)
        if resolved:
            return resolved
    return None


_TWITCH_VOD_ID_RE = re.compile(
    r"(?:^|https?://)(?:(?:www|m)\.)?twitch\.tv/videos/(\d+)(?:[/?#]|$)",
    re.IGNORECASE,
)


def extract_twitch_vod_id(url: str) -> str | None:
    """Extract numeric Twitch VOD ID from a twitch.tv/videos/<id> URL."""
    if not url or not isinstance(url, str):
        return None
    m = _TWITCH_VOD_ID_RE.search(url.strip())
    return m.group(1) if m else None


def _resolve_twitch_timeout(timeout: float | None) -> float:
    if timeout is not None:
        return max(1.0, float(timeout))
    env_val = os.environ.get("QUIK_CLIP_TWITCH_TIMEOUT", "").strip()
    if env_val:
        try:
            parsed = float(env_val)
            if math.isfinite(parsed) and parsed > 0.0:
                return parsed
        except ValueError:
            pass
    return 600.0


def _unlink_partial_file(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def download_twitch_chat(
    url: str,
    output_path: Path,
    timeout: float | None = None,
) -> Path | None:
    """Download Twitch VOD chat JSON via TwitchDownloaderCLI; returns output_path if non-empty."""
    vod_id = extract_twitch_vod_id(url)
    if not vod_id:
        return None
    cli = find_twitch_downloader_cli()
    if not cli:
        return None
    eff_timeout = _resolve_twitch_timeout(timeout)
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        cli,
        "chatdownload",
        "--id",
        vod_id,
        "-o",
        str(out_path),
        "--collision",
        "Overwrite",
    ]
    try:
        res = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=eff_timeout,
        )
    except subprocess.TimeoutExpired:
        _unlink_partial_file(out_path)
        sys.stderr.write(
            f"[warn] TwitchDownloaderCLI chatdownload timed out after {eff_timeout:.0f}s for VOD {vod_id}\n"
        )
        return None
    except OSError as exc:
        _unlink_partial_file(out_path)
        sys.stderr.write(
            f"[warn] TwitchDownloaderCLI failed to start for VOD {vod_id}: {exc}\n"
        )
        return None
    if res.returncode != 0:
        _unlink_partial_file(out_path)
        lines = (res.stderr or res.stdout or "").strip().splitlines()
        detail = lines[-1][:200] if lines else f"exit code {res.returncode}"
        sys.stderr.write(
            f"[warn] TwitchDownloaderCLI chatdownload failed for VOD {vod_id} (rc={res.returncode}): {detail}\n"
        )
        return None
    if out_path.exists() and out_path.stat().st_size > 0:
        return out_path
    _unlink_partial_file(out_path)
    sys.stderr.write(
        f"[warn] TwitchDownloaderCLI finished for VOD {vod_id} but produced missing/empty file: {out_path}\n"
    )
    return None


_HEADER_STREAMER_OBJ_RE = re.compile(r'"streamer"\s*:\s*\{')
_HEADER_VIDEO_OBJ_RE = re.compile(r'"video"\s*:\s*\{')
_HEADER_COMMENTS_KEY_RE = re.compile(r'"comments"\s*:')
_HEADER_STREAMER_FIELD_RE = re.compile(
    r'"(?:name|display_name|login)"\s*:\s*"((?:[^"\\]|\\.)*)"'
)
_HEADER_VIDEO_FIELD_RE = re.compile(
    r'"(?:user_name|user_login)"\s*:\s*"((?:[^"\\]|\\.)*)"'
)


def _decode_json_str_literal(raw_escaped: str) -> str:
    try:
        val = json.loads(f'"{raw_escaped}"')
        return str(val).strip()
    except json.JSONDecodeError:
        return raw_escaped.strip()


def _extract_channel_from_header_obj(
    head: str,
    obj_re: re.Pattern[str],
    field_keys: tuple[str, ...],
    fallback_re: re.Pattern[str],
) -> str:
    m = obj_re.search(head)
    if not m:
        return ""
    brace_idx = m.end() - 1
    try:
        obj, _ = json.JSONDecoder().raw_decode(head, brace_idx)
        if isinstance(obj, dict):
            for key in field_keys:
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
            return ""
    except json.JSONDecodeError:
        pass
    # Truncated object fallback within the header prefix
    sub = head[brace_idx:]
    fm = fallback_re.search(sub)
    if fm:
        return _decode_json_str_literal(fm.group(1))
    return ""


def extract_chat_streamer_metadata(chat_path: Path) -> dict[str, str]:
    """Extract {channel, platform} metadata from TwitchDownloaderCLI JSON header without loading large files."""
    path = Path(chat_path)
    if path.name.lower().endswith(".live_chat.json") or not path.exists():
        return {}
    try:
        file_size = path.stat().st_size
    except OSError:
        return {}
    if file_size <= 0:
        return {}

    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            head = f.read(16384)
    except OSError:
        return {}

    head_stripped = head.lstrip()
    if not head_stripped or not head_stripped.startswith("{"):
        return {}
    if '"replayChatItemAction"' in head_stripped[:512]:
        return {}

    channel = ""
    if file_size <= 65536:
        try:
            raw = head if file_size <= 16384 else path.read_text(encoding="utf-8", errors="ignore")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict):
            streamer = data.get("streamer")
            if isinstance(streamer, dict):
                channel = str(
                    streamer.get("name")
                    or streamer.get("display_name")
                    or streamer.get("login")
                    or ""
                ).strip()
            if not channel:
                video = data.get("video")
                if isinstance(video, dict):
                    channel = str(
                        video.get("user_name")
                        or video.get("user_login")
                        or ""
                    ).strip()
            return {"channel": channel, "platform": "twitch"} if channel else {}

    # Large file (>64KB) or truncated prefix: header-only extraction before "comments"
    cm = _HEADER_COMMENTS_KEY_RE.search(head)
    header_slice = head[: cm.start()] if cm else head
    channel = _extract_channel_from_header_obj(
        header_slice,
        _HEADER_STREAMER_OBJ_RE,
        ("name", "display_name", "login"),
        _HEADER_STREAMER_FIELD_RE,
    )
    if not channel:
        channel = _extract_channel_from_header_obj(
            header_slice,
            _HEADER_VIDEO_OBJ_RE,
            ("user_name", "user_login"),
            _HEADER_VIDEO_FIELD_RE,
        )
    if channel:
        return {"channel": channel, "platform": "twitch"}
    return {}


HYPE_EMOTE_TOKENS: frozenset[str] = frozenset({
    "kekw", "lul", "lulw", "omegalul", "icant", "pepelaugh",
    "pog", "pogu", "pogchamp", "poggers", "pagman", "catjam",
    "monkas", "monkaw", "pepehands", "sadge", "aware", "despair",
    "xdd", "w", "ww", "www", "l", "lll",
    "nooo", "noooo", "clip", "clipit", "clipped",
    "clutch", "insane", "crazy", "goat", "cooked", "wtf",
    "lmaooo", "lmfao", "lmao", "bruh", "nahhh", "aintnoway",
    "cinema", "peak",
    "💀", "😭", "🔥", "😂", "🤯", "😱", "🗣️", "🐐",
})

BOT_AUTHORS: frozenset[str] = frozenset({
    "nightbot", "streamelements", "moobot", "fossabot",
    "wizebot", "streamlabs", "soundalerts",
})

_HYPE_WORD_TOKENS: frozenset[str] = frozenset(tok for tok in HYPE_EMOTE_TOKENS if tok.isascii())
_HYPE_EMOJI_TOKENS: tuple[str, ...] = tuple(tok for tok in HYPE_EMOTE_TOKENS if not tok.isascii())
_WORD_RE = re.compile(r"[a-z0-9]+")
_MULTI_PUNCT_RE = re.compile(r"(!{3,}|\?{3,})$")
_CLIP_CALL_TOKENS: frozenset[str] = frozenset({"clip", "clipit", "clipped"})
_CLIP_CALL_PHRASE_RE = re.compile(
    r"\b(?:clip\s+(?:that|it|this)|someone\s+clip|save\s+that|chat\s+clip|make\s+a\s+clip)\b",
    re.IGNORECASE,
)
_STRETCHED_HYPE_RE = re.compile(
    r"^(?:"
    r"no{3,}|"
    r"w{3,}|"
    r"l{3,}|"
    r"lmf?ao{2,}|"
    r"a?(?:ha){2,}h*|"
    r"bro{3,}|"
    r"na{2,}h+|"
    r"na+h{2,}|"
    r"wt+f{2,}|"
    r"pog{3,}|"
    r"shee+sh+|"
    r"let+s+go{2,}|"
    r"yo{3,}|"
    r"omg{2,}|"
    r"bru{2,}h+|"
    r"bru+h{2,}|"
    r"kekw{2,}|"
    r"lulw{2,}"
    r")$",
    re.IGNORECASE,
)
_SIGNOFF_PHRASE_RE = re.compile(
    r"\b(?:"
    r"good\s*night(?:\s+everyone)?|"
    r"gnite|"
    r"gn|"
    r"sleep\s+well|"
    r"(?:thanks|thank\s+you|ty)\s+for\s+the\s+stream|"
    r"(?:good|great)\s+stream|"
    r"see\s+ya|"
    r"cya|"
    r"bye\s+everyone|"
    r"night\s+(?:everyone|chat)|"
    r"sognight"
    r")\b",
    re.IGNORECASE,
)


def _is_signoff_message(text: str) -> bool:
    """Return True if chat text is a stream sign-off / farewell message."""
    stripped = text.strip()
    if not stripped:
        return False
    return bool(_SIGNOFF_PHRASE_RE.search(stripped))


def _is_clip_call(text: str) -> bool:
    """Return True if chat text is explicitly calling to clip the moment."""
    stripped = text.strip()
    if not stripped:
        return False
    if _CLIP_CALL_PHRASE_RE.search(stripped):
        return True
    tokens = _WORD_RE.findall(stripped.lower())
    return any(tok in _CLIP_CALL_TOKENS for tok in tokens)


def _is_all_caps_shout(text: str) -> bool:
    """Return True for shouting messages (>=4 alphabetic chars and >=85% uppercase)."""
    alphas = [ch for ch in text if ch.isalpha()]
    if len(alphas) < 4:
        return False
    upper = sum(1 for ch in alphas if ch.isupper())
    return (upper / len(alphas)) >= 0.85


def _extract_yt_live_chat_message(obj: dict[str, Any]) -> dict[str, Any] | None:
    """Extract {t, text, author} from a single yt-dlp live_chat NDJSON object."""
    action = obj.get("replayChatItemAction")
    if not isinstance(action, dict):
        return None
    msec = action.get("videoOffsetTimeMsec")
    if msec is None:
        return None
    try:
        t = float(msec) / 1000.0
    except (TypeError, ValueError):
        return None
    if t < 0.0:
        return None

    text = ""
    author = ""
    matched = False
    for sub in action.get("actions") or []:
        if not isinstance(sub, dict):
            continue
        add_act = sub.get("addChatItemAction")
        if not isinstance(add_act, dict):
            continue
        item = add_act.get("item")
        if not isinstance(item, dict):
            continue
        renderer = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer")
        if not isinstance(renderer, dict):
            continue
        matched = True
        msg_obj = renderer.get("message")
        if isinstance(msg_obj, dict):
            parts: list[str] = []
            for run in msg_obj.get("runs") or []:
                if not isinstance(run, dict):
                    continue
                if "text" in run:
                    parts.append(str(run["text"]))
                elif isinstance(run.get("emoji"), dict):
                    emoji = run["emoji"]
                    emoji_id = str(emoji.get("emojiId") or "")
                    shortcuts = emoji.get("shortcuts")
                    if emoji_id and any(em in emoji_id for em in _HYPE_EMOJI_TOKENS):
                        parts.append(emoji_id)
                    elif isinstance(shortcuts, list) and shortcuts:
                        parts.append(str(shortcuts[0]))
                    elif emoji_id:
                        parts.append(emoji_id)
            text = "".join(parts)
        author_obj = renderer.get("authorName")
        if isinstance(author_obj, dict) and author_obj.get("simpleText"):
            author = str(author_obj["simpleText"])
        break
    if not matched:
        return None
    return {"t": t, "text": text, "author": author}


def _extract_generic_chat_message(item: dict[str, Any]) -> dict[str, Any] | None:
    """Extract {t, text, author[, emote_count, bits]} from a TwitchDownloader comment or generic chat dict."""
    val = item.get(
        "content_offset_seconds",
        item.get("offset", item.get("t", item.get("timestamp"))),
    )
    if val is None or isinstance(val, bool):
        return None
    try:
        t = float(val)
    except (TypeError, ValueError):
        return None
    if t < 0.0:
        return None

    text = ""
    emote_count = 0
    bits = 0
    msg_field = item.get("message")
    if isinstance(msg_field, dict):
        if msg_field.get("body") is not None:
            text = str(msg_field["body"])
        elif isinstance(msg_field.get("fragments"), list):
            text = "".join(
                str(f.get("text", ""))
                for f in msg_field["fragments"]
                if isinstance(f, dict)
            )
        emoticons = msg_field.get("emoticons")
        emoticons_cnt = (
            sum(1 for e in emoticons if isinstance(e, dict) and e)
            if isinstance(emoticons, list)
            else 0
        )
        fragments = msg_field.get("fragments")
        frag_emote_cnt = (
            sum(
                1
                for f in fragments
                if isinstance(f, dict) and isinstance(f.get("emoticon"), dict) and bool(f.get("emoticon"))
            )
            if isinstance(fragments, list)
            else 0
        )
        emote_count = max(emoticons_cnt, frag_emote_cnt)
        raw_bits = msg_field.get("bits_spent")
        if raw_bits is not None and not isinstance(raw_bits, bool):
            try:
                bits = max(0, int(raw_bits))
            except (TypeError, ValueError):
                bits = 0
    elif isinstance(msg_field, str):
        text = msg_field
    elif item.get("text") is not None:
        text = str(item["text"])
    elif item.get("body") is not None:
        text = str(item["body"])

    if emote_count == 0:
        raw_ec = item.get("emote_count")
        if raw_ec is not None and not isinstance(raw_ec, bool):
            try:
                emote_count = max(0, int(raw_ec))
            except (TypeError, ValueError):
                emote_count = 0
    if bits == 0:
        raw_top_bits = item.get("bits_spent", item.get("bits"))
        if raw_top_bits is not None and not isinstance(raw_top_bits, bool):
            try:
                bits = max(0, int(raw_top_bits))
            except (TypeError, ValueError):
                bits = 0

    author = ""
    commenter = item.get("commenter")
    if isinstance(commenter, dict):
        author = str(commenter.get("display_name") or commenter.get("name") or "")
    else:
        raw_author = item.get("author", item.get("user", item.get("username", "")))
        if raw_author is not None:
            author = str(raw_author)

    out: dict[str, Any] = {"t": t, "text": text, "author": author}
    if emote_count > 0:
        out["emote_count"] = emote_count
    if bits > 0:
        out["bits"] = bits
    return out


def load_chat_messages(chat_path: Path) -> list[dict[str, Any]]:
    """Parse chat messages ({t, text, author}) from TwitchDownloader JSON, yt-dlp live_chat.json, or generic JSON."""
    raw_text = chat_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        return []

    messages: list[dict[str, Any]] = []
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError:
        # yt-dlp .live_chat.json is NDJSON (one JSON object per line)
        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                parsed = _extract_yt_live_chat_message(obj)
                if parsed is not None:
                    messages.append(parsed)
        messages.sort(key=lambda m: m["t"])
        return messages

    if isinstance(data, dict):
        if "replayChatItemAction" in data:
            parsed = _extract_yt_live_chat_message(data)
            if parsed is not None:
                messages.append(parsed)
        else:
            comments = data.get("comments") or data.get("messages") or []
            for item in comments:
                if isinstance(item, dict):
                    parsed = _extract_generic_chat_message(item)
                    if parsed is not None:
                        messages.append(parsed)
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                t = float(item)
                if t >= 0.0:
                    messages.append({"t": t, "text": "", "author": ""})
            elif isinstance(item, dict):
                parsed = (
                    _extract_yt_live_chat_message(item)
                    if "replayChatItemAction" in item
                    else _extract_generic_chat_message(item)
                )
                if parsed is not None:
                    messages.append(parsed)

    messages.sort(key=lambda m: m["t"])
    return messages


def load_chat_offsets(chat_path: Path) -> list[float]:
    """Parse message timestamps (seconds from VOD start) from TwitchDownloader JSON, yt-dlp live_chat.json, or generic JSON."""
    return [float(m["t"]) for m in load_chat_messages(chat_path)]


def _analyze_chat_message(
    text: str,
    emote_count: int = 0,
    bits: int = 0,
) -> tuple[float, bool, bool, bool]:
    """Return (weight, is_hype, is_clip_call, is_signoff) for a non-bot chat message."""
    stripped = text.strip()
    eff_emotes = max(0, int(emote_count))
    eff_bits = max(0, int(bits))
    if not stripped and eff_emotes == 0 and eff_bits < 100:
        return 1.0, False, False, False

    if stripped and _is_signoff_message(stripped):
        return 0.25, False, False, True

    tokens = _WORD_RE.findall(stripped.lower()) if stripped else []
    hype_hits = sum(
        1
        for tok in tokens
        if tok in _HYPE_WORD_TOKENS or _STRETCHED_HYPE_RE.match(tok)
    )
    if stripped:
        hype_hits += sum(stripped.count(em) for em in _HYPE_EMOJI_TOKENS)

    is_clip = bool(
        stripped
        and (
            _CLIP_CALL_PHRASE_RE.search(stripped)
            or any(tok in _CLIP_CALL_TOKENS for tok in tokens)
        )
    )
    has_punct_hype = bool(_MULTI_PUNCT_RE.search(stripped)) if stripped else False
    is_caps = _is_all_caps_shout(stripped) if stripped else False

    effective_hits = max(hype_hits, eff_emotes)

    if is_clip:
        weight = 3.5
        is_hype = True
    elif effective_hits >= 3:
        weight = 3.5
        is_hype = True
    elif effective_hits == 2:
        weight = 3.0
        is_hype = True
    elif effective_hits == 1 or has_punct_hype:
        weight = 2.5
        is_hype = True
    elif is_caps:
        weight = 2.0
        is_hype = True
    else:
        weight = 1.0
        is_hype = False

    if eff_bits >= 100:
        is_hype = True
        bits_bonus = 1.5 if eff_bits >= 500 else 1.0
        weight = min(5.0, max(weight + bits_bonus, 2.5))

    return weight, is_hype, is_clip, False


def _score_chat_message(
    text: str,
    emote_count: int = 0,
    bits: int = 0,
) -> tuple[float, bool]:
    """Return (weight, is_hype) for a non-bot chat message."""
    weight, is_hype, _, _ = _analyze_chat_message(text, emote_count=emote_count, bits=bits)
    return weight, is_hype


def compute_chat_bins(
    offsets: list[float] | list[dict[str, Any]],
    duration: float | None = None,
    bin_sec: float = 10.0,
) -> list[dict[str, float]]:
    """Bucket chat offsets or message dicts into fixed-width bins with anti-spam, emote, and burst scoring."""
    if not offsets:
        return []
    bin_sec = max(1.0, float(bin_sec))

    # Tuple: (t, weight, is_hype, author, is_clip_call, is_signoff)
    entries: list[tuple[float, float, bool, str, bool, bool]] = []
    for item in offsets:
        if isinstance(item, dict):
            author = str(item.get("author", "") or "").strip().lower()
            text = str(item.get("text", "") or "")
            if author in BOT_AUTHORS or text.strip().startswith("!"):
                continue
            raw_t = item.get("t", item.get("offset", item.get("content_offset_seconds")))
            if raw_t is None or isinstance(raw_t, bool):
                continue
            try:
                t = float(raw_t)
            except (TypeError, ValueError):
                continue
            if t < 0.0:
                continue
            raw_ec = item.get("emote_count", 0)
            emote_count = int(raw_ec) if isinstance(raw_ec, (int, float)) and not isinstance(raw_ec, bool) else 0
            raw_bits = item.get("bits", item.get("bits_spent", 0))
            bits = int(raw_bits) if isinstance(raw_bits, (int, float)) and not isinstance(raw_bits, bool) else 0
            weight, is_hype, is_clip, is_signoff = _analyze_chat_message(
                text,
                emote_count=emote_count,
                bits=bits,
            )
            entries.append((t, weight, is_hype, author, is_clip, is_signoff))
        elif isinstance(item, (int, float)) and not isinstance(item, bool):
            t = float(item)
            if t >= 0.0:
                entries.append((t, 1.0, False, "", False, False))

    if not entries:
        return []

    max_t = max(t for t, _, _, _, _, _ in entries)
    total_dur = max(duration or 0.0, max_t + bin_sec)
    n_bins = max(1, int(np.ceil(total_dur / bin_sec)))
    raw_counts = np.zeros(n_bins, dtype=np.int32)
    weighted_counts = np.zeros(n_bins, dtype=np.float32)
    hype_counts = np.zeros(n_bins, dtype=np.int32)
    clip_calls = np.zeros(n_bins, dtype=np.int32)
    signoff_counts = np.zeros(n_bins, dtype=np.int32)
    author_bin_counts: list[dict[str, int]] = [{} for _ in range(n_bins)]
    author_bin_clip_seen: list[set[str]] = [set() for _ in range(n_bins)]
    authored_msg_counts = np.zeros(n_bins, dtype=np.int32)

    for t, weight, is_hype, author, is_clip, is_signoff in entries:
        idx = min(n_bins - 1, max(0, int(t // bin_sec)))
        eff_weight = weight
        if author:
            authored_msg_counts[idx] += 1
            prior = author_bin_counts[idx].get(author, 0)
            eff_weight = weight / (1.0 + 0.75 * prior)
            author_bin_counts[idx][author] = prior + 1
        raw_counts[idx] += 1
        weighted_counts[idx] += eff_weight
        if is_hype:
            hype_counts[idx] += 1
        if is_signoff:
            signoff_counts[idx] += 1
        if is_clip:
            if author:
                if author not in author_bin_clip_seen[idx]:
                    author_bin_clip_seen[idx].add(author)
                    clip_calls[idx] += 1
            else:
                clip_calls[idx] += 1

    med = float(np.median(weighted_counts))
    mad = float(np.median(np.abs(weighted_counts - med)))
    std = float(np.std(weighted_counts))
    raw_global_scale = (1.4826 * mad) if mad > 1e-6 else std
    global_scale = max(raw_global_scale, 2.0, 0.25 * med)

    lookback = 6
    outro_start_t = max(0.0, total_dur - 90.0)
    bins: list[dict[str, float]] = []
    for idx in range(n_bins):
        cnt = int(raw_counts[idx])
        w_cnt = float(weighted_counts[idx])
        h_cnt = int(hype_counts[idx])
        s_cnt = int(signoff_counts[idx])
        u_authors = len(author_bin_counts[idx])
        c_calls = int(clip_calls[idx])
        hype_ratio = (h_cnt / cnt) if cnt > 0 else 0.0
        signoff_ratio = (s_cnt / cnt) if cnt > 0 else 0.0

        global_z = max(0.0, (w_cnt - med) / global_scale) if cnt > 0 else 0.0

        raw_burst_z = 0.0
        if idx > 0 and cnt > 0:
            win = weighted_counts[max(0, idx - lookback) : idx]
            local_med = float(np.median(win))
            if w_cnt > local_med:
                local_mad = float(np.median(np.abs(win - local_med)))
                local_std = float(np.std(win))
                raw_local_scale = (1.4826 * local_mad) if local_mad > 1e-6 else local_std
                local_scale = max(raw_local_scale, 2.0, 0.25 * local_med)
                raw_burst_z = max(0.0, (w_cnt - local_med) / local_scale)

        diversity = 1.0
        if int(authored_msg_counts[idx]) > 0:
            if u_authors == 1:
                diversity = 0.50 if cnt == 1 else 0.35
            elif u_authors == 2 and cnt >= 6:
                diversity = 0.55

        burst_z = raw_burst_z * diversity
        clip_boost = min(2.5, 0.75 * c_calls) * diversity
        z = max(0.0, max(global_z * diversity, 0.85 * burst_z) + clip_boost) if cnt > 0 else 0.0

        bin_t = idx * bin_sec
        if signoff_ratio >= 0.45 or (bin_t >= outro_start_t and signoff_ratio >= 0.25):
            burst_z *= 0.2
            z *= 0.2

        bins.append({
            "t": round(bin_t, 2),
            "count": cnt,
            "weighted": round(w_cnt, 2),
            "hype_count": h_cnt,
            "unique_authors": u_authors,
            "clip_calls": c_calls,
            "signoff_count": s_cnt,
            "signoff_ratio": round(signoff_ratio, 3),
            "hype_ratio": round(hype_ratio, 3),
            "burst_z": round(burst_z, 3),
            "z": round(z, 3),
        })
    return bins


def _is_16k_mono_pcm16_wav(wav_path: Path) -> bool:
    """Return True iff wav_path is a readable 16kHz mono 16-bit PCM WAV file."""
    try:
        with wave.open(str(wav_path), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == 16000
            )
    except (OSError, wave.Error):
        return False


def load_or_extract_signals(
    source: Path,
    work_dir: Path,
    whisper_model: str = "large-v3-turbo",
    no_asr: bool = False,
    asr_config: AsrConfig | None = None,
    detection_config: DetectionConfig | None = None,
    force: bool = False,
    extra_hotwords: Sequence[str] = (),
    ocr_vocab: bool = True,
    info_json: Path | None = None,
    chat_messages: list[dict[str, Any]] | None = None,
) -> tuple[VideoMeta, list[float], list[dict[str, float]], list[WordTiming]]:
    """Load cached signals from work_dir if source mtime/size and stage stamp match, else extract and cache."""
    stat = source.stat()
    effective_no_asr = no_asr or (asr_config is not None and not asr_config.enabled)
    effective_model = asr_config.model if asr_config is not None else whisper_model
    eff_vad_filter = asr_config.vad_filter if asr_config is not None else AsrConfig.vad_filter
    eff_no_speech = asr_config.no_speech_threshold if asr_config is not None else AsrConfig.no_speech_threshold
    eff_avg_logprob = asr_config.avg_logprob_min if asr_config is not None else AsrConfig.avg_logprob_min
    eff_compute_type = asr_config.compute_type if asr_config is not None else AsrConfig.compute_type
    min_scene_len = detection_config.min_scene_len if detection_config is not None else 30
    scene_threshold = detection_config.scene_threshold if detection_config is not None else 3.0
    eff_info_json = info_json
    if eff_info_json is None:
        sibling_info = source.with_suffix(".info.json")
        if sibling_info.exists():
            eff_info_json = sibling_info

    glossary: list[str] = []
    if not effective_no_asr:
        glossary = harvest_asr_glossary(
            source,
            info_json=eff_info_json,
            chat_messages=chat_messages,
            extra_hotwords=extra_hotwords,
            ocr_vocab=ocr_vocab,
        )
    hotwords_hash = stage_hash({"glossary": glossary, "ocr_vocab": bool(ocr_vocab)})

    asr_tag = "noasr" if effective_no_asr else effective_model.replace("/", "_")
    cache_path = work_dir / f"{source.stem}_{asr_tag}_signals.json"
    fp = source_fingerprint(str(source), source)
    sig_digest = stage_hash({
        "source": fp,
        "no_asr": effective_no_asr,
        "model": effective_model,
        "vad_filter": eff_vad_filter,
        "no_speech_threshold": eff_no_speech,
        "avg_logprob_min": eff_avg_logprob,
        "compute_type": eff_compute_type,
        "min_scene_len": min_scene_len,
        "scene_threshold": scene_threshold,
        "hotwords": hotwords_hash,
    })
    stamp = {} if force else load_stamp(work_dir, source.stem)
    stamp_ok = (not stamp.get("stages")) or stamp_matches(stamp, "signals", sig_digest)
    if not force and stamp_ok and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                cached.get("source_size") == stat.st_size
                and cached.get("source_mtime_ns") == stat.st_mtime_ns
            ):
                m = cached["meta"]
                meta = VideoMeta(width=int(m["width"]), height=int(m["height"]), fps=float(m["fps"]), duration=float(m["duration"]))
                scenes = [float(x) for x in cached.get("scenes", [])]
                audio_bins = list(cached.get("audio_bins", []))
                words = [
                    WordTiming(start=float(w["start"]), end=float(w["end"]), word=str(w["word"]), prob=float(w["prob"]))
                    for w in cached.get("words", [])
                ]
                return meta, scenes, audio_bins, words
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            sys.stderr.write(f"[warn] ignoring unreadable signal cache {cache_path}: {exc}\n")

    meta = probe_video(source)
    wav_path: Path | None = None
    if source.suffix.lower() == ".wav":
        if _is_16k_mono_pcm16_wav(source):
            wav_path = source
        else:
            target_wav = work_dir / f"{source.stem}.wav"
            if target_wav.resolve() == source.resolve():
                target_wav = work_dir / f"{source.stem}_16k.wav"
            wav_path = extract_audio_wav(source, target_wav)
    elif has_audio_stream(source):
        wav_path = extract_audio_wav(source, work_dir / f"{source.stem}.wav")

    scenes = (
        detect_scenes(source, min_scene_len=min_scene_len, threshold=scene_threshold)
        if meta.width > 0 and meta.height > 0
        else []
    )
    if wav_path is not None:
        audio_bins = compute_audio_bins(wav_path)
        words = (
            []
            if effective_no_asr
            else transcribe_audio(
                wav_path,
                model_size=effective_model,
                asr_config=asr_config,
                hotwords=glossary,
            )
        )
    else:
        audio_bins = []
        words = []

    payload = {
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "meta": {"width": meta.width, "height": meta.height, "fps": meta.fps, "duration": meta.duration},
        "scenes": scenes,
        "audio_bins": audio_bins,
        "words": [{"start": w.start, "end": w.end, "word": w.word, "prob": w.prob} for w in words],
    }
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_path, cache_path)
    record_stage(work_dir, source.stem, "signals", sig_digest, artifact=cache_path, fingerprint=fp)
    return meta, scenes, audio_bins, words


def ingest_audio_and_chat(url: str, work_dir: Path) -> dict[str, Any]:
    """Download audio-only + info.json + live_chat subs via yt-dlp (plus TwitchDownloaderCLI fallback)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(work_dir / "%(title).80B [%(id)s].%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-x",
        "--audio-format", "wav",
        "--postprocessor-args", "ExtractAudio:-ac 1 -ar 16000",
        "--write-info-json",
        "--write-subs", "--sub-langs", "live_chat",
        "--print", "after_move:filepath",
        "-o", out_tmpl,
        url,
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    printed = [Path(line.strip()) for line in res.stdout.splitlines() if line.strip()]
    audio_path = next((p for p in reversed(printed) if p.exists()), None)
    if audio_path is None:
        wavs = sorted(work_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not wavs:
            raise FileNotFoundError("yt-dlp -x finished but no audio file was found")
        audio_path = wavs[0]

    info_json = audio_path.with_suffix(".info.json")
    chat_path = find_chat_file(audio_path)
    if chat_path is None and extract_twitch_vod_id(url):
        chat_out = audio_path.with_suffix(".chat.json")
        chat_path = download_twitch_chat(url, chat_out)

    meta = probe_video(audio_path)
    return {
        "audio_path": audio_path,
        "info_json": info_json if info_json.exists() else None,
        "chat_path": chat_path,
        "duration": meta.duration,
    }


def download_video_section(
    url: str,
    start: float,
    end: float,
    out_dir: Path,
    stem: str = "section",
) -> Path:
    """Download only a specific timestamp section [start, end] from a URL via yt-dlp."""
    out_dir.mkdir(parents=True, exist_ok=True)
    section_arg = f"*{max(0.0, start):.2f}-{max(start + 1.0, end):.2f}"
    out_tmpl = str(out_dir / f"{stem}.%(ext)s")
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b",
        "--merge-output-format", "mp4",
        "--download-sections", section_arg,
        "--force-keyframes-at-cuts",
        "--print", "after_move:filepath",
        "-o", out_tmpl,
        url,
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, text=True)
    printed = [Path(line.strip()) for line in res.stdout.splitlines() if line.strip()]
    mp4 = next((p for p in reversed(printed) if p.exists()), None)
    if mp4 is None:
        cand = out_dir / f"{stem}.mp4"
        if cand.exists():
            return cand
        raise FileNotFoundError(f"yt-dlp section download produced no file for {section_arg}")
    return mp4
