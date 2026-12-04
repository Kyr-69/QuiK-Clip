"""Signal extraction: ffprobe, audio RMS/spectral spikes, PySceneDetect, faster-whisper, yt-dlp heatmap."""

from __future__ import annotations

import gc
import json
import shutil
import subprocess
import sys
import wave
from dataclasses import dataclass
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
    prob: float


def probe_video(video_path: Path) -> VideoMeta:
    """Probe video dimensions, fps, and duration via ffprobe (falls back to audio-only duration)."""
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True)
    data = json.loads(out)
    vstream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if vstream is None:
        duration = float(data.get("format", {}).get("duration", 0.0))
        return VideoMeta(width=0, height=0, fps=0.0, duration=duration)
    num, den = map(float, vstream["r_frame_rate"].split("/"))
    fps = num / den if den else 60.0
    duration = float(vstream.get("duration") or data["format"]["duration"])
    return VideoMeta(
        width=int(vstream["width"]),
        height=int(vstream["height"]),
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


def extract_audio_wav(video_path: Path, wav_path: Path) -> Path:
    """Extract 16kHz mono PCM WAV for ASR and audio peak analysis."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video_path),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
            str(wav_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return wav_path


def detect_scenes(video_path: Path, min_scene_len: int = 30, threshold: float = 3.0) -> list[float]:
    """Detect hard scene cuts using PySceneDetect AdaptiveDetector."""
    video = open_video(str(video_path))
    manager = SceneManager()
    manager.add_detector(AdaptiveDetector(adaptive_threshold=threshold, min_scene_len=min_scene_len))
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


def compute_audio_bins(wav_path: Path, bin_sec: float = 1.0) -> list[dict[str, float]]:
    """Compute per-second RMS dBFS and spectral centroid from 16kHz mono WAV."""
    samples, rate = _load_wav_float32(wav_path)
    step = max(1, int(rate * bin_sec))
    bins: list[dict[str, float]] = []
    for idx in range(0, len(samples), step):
        chunk = samples[idx : idx + step]
        if len(chunk) < step // 4:
            continue
        rms = float(np.sqrt(np.mean(chunk ** 2)) + 1e-9)
        db = float(20.0 * np.log10(rms))
        spec = np.abs(np.fft.rfft(chunk))
        freqs = np.fft.rfftfreq(len(chunk), d=1.0 / rate)
        centroid = float(np.sum(freqs * spec) / (np.sum(spec) + 1e-9))
        bins.append({
            "t": round(idx / rate, 2),
            "db": round(db, 2),
            "centroid": round(centroid, 1),
        })
    return bins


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
) -> list[WordTiming]:
    """Run faster-whisper with Silero VAD and confidence filtering, then free VRAM."""
    import torch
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

    audio_np, _ = _load_wav_float32(wav_path)
    words: list[WordTiming] = []
    model = None
    try:
        try:
            model = WhisperModel(model_size, device=device, compute_type=compute_type)
            segments_iter, _ = model.transcribe(
                audio_np,
                word_timestamps=True,
                vad_filter=vad_filter,
                no_speech_threshold=no_speech_threshold,
            )
            segments = list(segments_iter)
        except RuntimeError as exc:
            if device == "cuda" and ("libcublas" in str(exc) or "cublas" in str(exc).lower() or "cuda" in str(exc).lower()):
                model = WhisperModel(model_size, device="cpu", compute_type="int8")
                segments_iter, _ = model.transcribe(
                    audio_np,
                    word_timestamps=True,
                    vad_filter=vad_filter,
                    no_speech_threshold=no_speech_threshold,
                )
                segments = list(segments_iter)
            else:
                raise
        for seg in segments:
            if seg.avg_logprob < avg_logprob_min:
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
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    return merge_subwords(words)


def load_yt_heatmap(info_json_path: Path, lag_shift_sec: float = 4.0) -> list[dict[str, float]]:
    """Load yt-dlp heatmap and shift peaks backward to compensate for viewer reaction lag."""
    if not info_json_path.exists():
        return []
    data: dict[str, Any] = json.loads(info_json_path.read_text(encoding="utf-8"))
    raw = data.get("heatmap") or []
    shifted: list[dict[str, float]] = []
    for item in raw:
        t_mid = (float(item["start_time"]) + float(item["end_time"]) ) * 0.5 - lag_shift_sec
        shifted.append({
            "t": max(0.0, round(t_mid, 2)),
            "value": float(item.get("value", 0.0)),
        })
    return shifted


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


def load_chat_offsets(chat_path: Path) -> list[float]:
    """Parse message timestamps (seconds from VOD start) from TwitchDownloader JSON, yt-dlp live_chat.json, or generic JSON."""
    raw_text = chat_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        return []

    offsets: list[float] = []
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
            action = obj.get("replayChatItemAction") or {}
            msec = action.get("videoOffsetTimeMsec")
            if msec is not None:
                try:
                    t = float(msec) / 1000.0
                    if t >= 0.0:
                        offsets.append(t)
                except (TypeError, ValueError):
                    pass
        return sorted(offsets)

    if isinstance(data, dict):
        comments = data.get("comments") or data.get("messages") or []
        for item in comments:
            if isinstance(item, dict):
                val = item.get("content_offset_seconds", item.get("offset", item.get("t")))
                if val is not None:
                    t = float(val)
                    if t >= 0.0:
                        offsets.append(t)
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (int, float)):
                if float(item) >= 0.0:
                    offsets.append(float(item))
            elif isinstance(item, dict):
                val = item.get("content_offset_seconds", item.get("offset", item.get("t", item.get("timestamp"))))
                if val is not None:
                    t = float(val)
                    if t >= 0.0:
                        offsets.append(t)
    return sorted(offsets)


def compute_chat_bins(
    offsets: list[float],
    duration: float | None = None,
    bin_sec: float = 10.0,
) -> list[dict[str, float]]:
    """Bucket chat messages into fixed-width bins (default 10s) and compute spike z-scores."""
    if not offsets:
        return []
    bin_sec = max(1.0, float(bin_sec))
    max_t = max(offsets)
    total_dur = max(duration or 0.0, max_t + bin_sec)
    n_bins = max(1, int(np.ceil(total_dur / bin_sec)))
    counts = np.zeros(n_bins, dtype=np.float32)
    for t in offsets:
        idx = min(n_bins - 1, max(0, int(t // bin_sec)))
        counts[idx] += 1.0

    med = float(np.median(counts))
    std = float(np.std(counts)) + 1e-6
    bins: list[dict[str, float]] = []
    for idx, cnt in enumerate(counts):
        z = max(0.0, (float(cnt) - med) / std)
        bins.append({
            "t": round(idx * bin_sec, 2),
            "count": int(cnt),
            "z": round(z, 3),
        })
    return bins


def load_or_extract_signals(
    source: Path,
    work_dir: Path,
    whisper_model: str = "large-v3-turbo",
    no_asr: bool = False,
    asr_config: AsrConfig | None = None,
    detection_config: DetectionConfig | None = None,
    force: bool = False,
) -> tuple[VideoMeta, list[float], list[dict[str, float]], list[WordTiming]]:
    """Load cached signals from work_dir if source mtime/size and stage stamp match, else extract and cache."""
    stat = source.stat()
    effective_no_asr = no_asr or (asr_config is not None and not asr_config.enabled)
    effective_model = asr_config.model if asr_config is not None else whisper_model
    min_scene_len = detection_config.min_scene_len if detection_config is not None else 30
    scene_threshold = detection_config.scene_threshold if detection_config is not None else 3.0
    asr_tag = "noasr" if effective_no_asr else effective_model.replace("/", "_")
    cache_path = work_dir / f"{source.stem}_{asr_tag}_signals.json"
    fp = source_fingerprint(str(source), source)
    sig_digest = stage_hash({
        "source": fp,
        "no_asr": effective_no_asr,
        "model": effective_model,
        "min_scene_len": min_scene_len,
        "scene_threshold": scene_threshold,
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
    if source.suffix.lower() == ".wav":
        wav_path = source
    else:
        wav_path = extract_audio_wav(source, work_dir / f"{source.stem}.wav")
    scenes = (
        detect_scenes(source, min_scene_len=min_scene_len, threshold=scene_threshold)
        if meta.width > 0 and meta.height > 0
        else []
    )
    audio_bins = compute_audio_bins(wav_path)
    words = ([] if effective_no_asr else transcribe_audio(wav_path, model_size=effective_model, asr_config=asr_config))

    payload = {
        "source_size": stat.st_size,
        "source_mtime_ns": stat.st_mtime_ns,
        "meta": {"width": meta.width, "height": meta.height, "fps": meta.fps, "duration": meta.duration},
        "scenes": scenes,
        "audio_bins": audio_bins,
        "words": [{"start": w.start, "end": w.end, "word": w.word, "prob": w.prob} for w in words],
    }
    cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    record_stage(work_dir, source.stem, "signals", sig_digest, artifact=cache_path, fingerprint=fp)
    return meta, scenes, audio_bins, words


def ingest_audio_and_chat(url: str, work_dir: Path) -> dict[str, Any]:
    """Download audio-only + info.json + live_chat subs via yt-dlp (plus TwitchDownloaderCLI fallback)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(work_dir / "%(title).80B [%(id)s].%(ext)s")
    cmd = [
        "yt-dlp",
        "-x",
        "--audio-format", "wav",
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
    if chat_path is None and "twitch.tv/videos/" in url and shutil.which("TwitchDownloaderCLI"):
        vod_id = url.rstrip("/").split("/")[-1].split("?")[0]
        chat_out = audio_path.with_suffix(".chat.json")
        if vod_id.isdigit() and not chat_out.exists():
            subprocess.run(
                ["TwitchDownloaderCLI", "chatdownload", "--id", vod_id, "-o", str(chat_out)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if chat_out.exists():
            chat_path = chat_out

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
