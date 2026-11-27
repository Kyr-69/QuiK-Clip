"""9:16 layout modes: blur-stack, YOLO+ByteTrack sendcmd crop, split-stack, and AI greenscreen cutout."""

from __future__ import annotations

import gc
import subprocess
from itertools import pairwise
from pathlib import Path
from typing import Any

import cv2
import numpy as np


def build_blur_stack_filter(
    width: int = 1080,
    height: int = 1920,
    blur_radius: int = 25,
    blur_brightness: float = -0.12,
) -> str:
    """16:9 sharp center overlay over darkened, blurred 9:16 background."""
    return (
        "split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},boxblur={int(blur_radius)}:5,eq=brightness={blur_brightness:.3f}[bg2];"
        f"[fg]scale={width}:-2[fg2];"
        "[bg2][fg2]overlay=(W-w)/2:(H-h)/2,setsar=1"
    )


def build_split_stack_filter(
    cam_box: tuple[int, int, int, int],
    game_track_filter: str | None = None,
    width: int = 1080,
    height: int = 1920,
) -> str:
    """Facecam corner (top 35%) + tracked gameplay (bottom 65%) stacked to width x height."""
    cx, cy, cw, ch = cam_box
    cam_h = round(height * 0.35) & ~1
    game_h = height - cam_h
    if game_track_filter:
        game_chain = f"[game]{game_track_filter}[game2];"
    else:
        game_chain = f"[game]scale=-2:{game_h},crop={width}:{game_h}[game2];"
    return (
        "split=2[cam][game];"
        f"[cam]crop={cw}:{ch}:{cx}:{cy},scale={width}:{cam_h}:force_original_aspect_ratio=increase,crop={width}:{cam_h}:(iw-{width})/2:(ih-{cam_h})*0.20[cam2];"
        + game_chain
        + "[cam2][game2]vstack=inputs=2,setsar=1"
    )


def build_dual_cam_filter(
    top_box: tuple[int, int, int, int],
    bot_box: tuple[int, int, int, int],
    width: int = 1080,
    height: int = 1920,
) -> str:
    """Stack two side-by-side cams vertically into width x height (50/50 split)."""
    tx, ty, tw, th = top_box
    bx, by, bw, bh = bot_box
    half_h = (height // 2) & ~1
    return (
        "split=2[top][bot];"
        f"[top]crop={tw}:{th}:{tx}:{ty},scale={width}:{half_h}:force_original_aspect_ratio=increase,crop={width}:{half_h}:(iw-{width})/2:(ih-{half_h})*0.20[top2];"
        f"[bot]crop={bw}:{bh}:{bx}:{by},scale={width}:{half_h}:force_original_aspect_ratio=increase,crop={width}:{half_h}:(iw-{width})/2:(ih-{half_h})*0.20[bot2];"
        "[top2][bot2]vstack=inputs=2,setsar=1"
    )


def detect_dual_cam_regions(
    video_path: Path,
    start: float,
    duration: float,
    src_w: int,
    src_h: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Detect side-by-side dual-cam split (e.g. Omegle) and trim any bottom bright UI bar."""
    sample_t = start + min(duration * 0.5, 5.0)
    cmd = [
        "ffmpeg", "-v", "quiet", "-ss", f"{sample_t:.3f}", "-t", "1",
        "-i", str(video_path), "-vf", "fps=1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = src_w * src_h * 3
    content_h = src_h
    split_x = (src_w // 2) & ~1
    if len(raw) >= frame_bytes:
        fr = np.frombuffer(raw[:frame_bytes], dtype=np.uint8).reshape((src_h, src_w, 3))
        gray = fr.mean(axis=2)
        # Trim uniform bright bottom UI bar (e.g., Omegle chat/controls below cams)
        row_means = gray.mean(axis=1)
        row_stds = gray.std(axis=1)
        for y in range(int(src_h * 0.55), src_h):
            if row_means[y] > 215.0 and row_stds[y] < 55.0:
                content_h = max(200, y & ~1)
                break
        # Refine vertical seam near center via column-gradient peak
        lo = int(src_w * 0.45)
        hi = int(src_w * 0.55)
        col_prof = gray[:content_h, lo:hi].mean(axis=0)
        seam_offset = int(np.argmax(np.abs(np.diff(col_prof))))
        split_x = (lo + seam_offset) & ~1

    left_box = (0, 0, split_x, content_h)
    right_x = min(src_w - 64, split_x + 2)
    right_w = (src_w - right_x) & ~1
    right_box = (right_x, 0, right_w, content_h)
    return left_box, right_box


def detect_facecam_regions(
    video_path: Path,
    start: float,
    duration: float,
    src_w: int,
    src_h: int,
    model_path: Path,
    model: Any = None,
) -> tuple[tuple[int, int, int, int] | None, list[tuple[int, int, int, int]]]:
    """Detect primary stationary corner/edge streamer cam box and all corner cam boxes (TL, ML, BL, TR, MR, BR).

    Requires spatial stability (low center jitter) and high presence so moving people in the
    main video are not mistaken for a corner webcam. Returns (None, []) when no webcam is found.
    """
    import torch
    from ultralytics import YOLO

    pipe_w = 640
    pipe_h = round(src_h * (pipe_w / src_w))
    pipe_h -= pipe_h % 2
    scale_x = src_w / pipe_w
    scale_y = src_h / pipe_h
    sample_fps = max(0.8, min(2.0, 24.0 / max(1.0, duration)))

    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps:.3f},scale={pipe_w}:{pipe_h}",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    frame_bytes = pipe_w * pipe_h * 3
    owns_model = model is None
    if owns_model:
        model = YOLO(str(model_path))

    buckets: dict[str, list[tuple[float, float, float, float, float]]] = {
        "TL": [], "ML": [], "BL": [], "TR": [], "MR": [], "BR": []
    }
    frames_buf: list[np.ndarray] = []

    try:
        assert proc.stdout is not None
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((pipe_h, pipe_w, 3)).copy()
            frames_buf.append(frame)
            res = model.predict(frame, classes=[0], conf=0.28, verbose=False)
            if not res or res[0].boxes is None or len(res[0].boxes) == 0:
                continue
            boxes = res[0].boxes.xyxy.cpu().numpy()
            confs = res[0].boxes.conf.cpu().numpy()
            per_bucket: dict[str, tuple[float, float, float, float, float]] = {}
            for (x1, y1, x2, y2), conf in zip(boxes, confs):
                bw, bh = x2 - x1, y2 - y1
                area_ratio = (bw * bh) / float(pipe_w * pipe_h)
                if not (0.006 <= area_ratio <= 0.12):
                    continue
                if (bh / float(pipe_h)) > 0.42 or (bw / float(pipe_w)) > 0.30:
                    continue
                cx_n = 0.5 * (x1 + x2) / pipe_w
                cy_n = 0.5 * (y1 + y2) / pipe_h
                side = "L" if cx_n <= 0.28 else ("R" if cx_n >= 0.72 else "")
                if not side:
                    continue
                vert = "T" if cy_n < 0.34 else ("M" if cy_n < 0.68 else "B")
                bk = vert + side
                c_val = float(conf)
                if bk not in per_bucket or c_val > per_bucket[bk][4]:
                    per_bucket[bk] = (float(x1), float(y1), float(x2), float(y2), c_val)
            for bk, item in per_bucket.items():
                buckets[bk].append(item)
    finally:
        rc = proc.wait()
        err_msg = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
        if owns_model:
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        if rc != 0:
            raise RuntimeError(f"ffmpeg facecam decode failed (exit {rc}): {err_msg}")

    n_frames = max(1, len(frames_buf))
    min_hits = max(3, round(n_frames * 0.40))
    arr_frames = np.stack(frames_buf, dtype=np.float32) if len(frames_buf) >= 2 else None

    best_bk = ""
    best_score = -1.0
    all_cam_boxes: list[tuple[int, int, int, int]] = []
    bucket_rects: dict[str, tuple[int, int, int, int]] = {}

    for bk, vals in buckets.items():
        if len(vals) < min_hits:
            continue
        arr = np.array(vals, dtype=np.float32)
        # Stationary webcam check: corner overlays have low box-center jitter across frames,
        # whereas people walking in the main scene move around.
        cxs_p = 0.5 * (arr[:, 0] + arr[:, 2]) / float(pipe_w)
        cys_p = 0.5 * (arr[:, 1] + arr[:, 3]) / float(pipe_h)
        if float(np.std(cxs_p)) > 0.045 or float(np.std(cys_p)) > 0.045:
            continue
        # Middle-edge buckets (ML/MR) must be flush against the frame edge to count as a cam
        med = np.median(arr[:, :4], axis=0)
        if bk in ("ML", "MR") and (med[0] / float(pipe_w) > 0.04 and med[2] / float(pipe_w) < 0.96):
            continue

        p10 = np.percentile(arr[:, :2], 10, axis=0)
        p90 = np.percentile(arr[:, 2:4], 90, axis=0)

        # Tightly bound the person region with horizontal/top breathing room,
        # while anchoring bottom y2 to the 92nd percentile so waist cuts stay flush.
        x1_s = p10[0] * scale_x
        y1_s = p10[1] * scale_y
        x2_s = p90[0] * scale_x
        y2_s = np.percentile(arr[:, 3], 92) * scale_y

        bw = x2_s - x1_s
        bh = y2_s - y1_s
        pad_x = max(24.0, bw * 0.18)
        pad_top = max(24.0, bh * 0.20)
        pad_bot = 4.0 if y2_s < src_h - 12 else 0.0

        rx1 = int(np.clip(round(x1_s - pad_x), 0, src_w - 64)) & ~1
        ry1 = int(np.clip(round(y1_s - pad_top), 0, src_h - 64)) & ~1
        rx2 = int(np.clip(round(x2_s + pad_x), rx1 + 64, src_w)) & ~1
        ry2 = int(np.clip(round(y2_s + pad_bot), ry1 + 64, src_h)) & ~1
        rect = (rx1, ry1, rx2 - rx1, ry2 - ry1)
        bucket_rects[bk] = rect
        all_cam_boxes.append(rect)

        # Compute temporal motion (MAD) inside the median box on pipe frames
        mx1 = int(np.clip(round(med[0]), 0, pipe_w - 4))
        my1 = int(np.clip(round(med[1]), 0, pipe_h - 4))
        mx2 = int(np.clip(round(med[2]), mx1 + 4, pipe_w))
        my2 = int(np.clip(round(med[3]), my1 + 4, pipe_h))
        if arr_frames is not None and mx2 > mx1 and my2 > my1:
            mad = float(np.mean(np.abs(np.diff(arr_frames[:, my1:my2, mx1:mx2], axis=0))))
        else:
            mad = 10.0

        presence = len(vals) / float(n_frames)
        med_conf = float(np.median(arr[:, 4]))
        # Strongly prefer true corners (especially left-side BL/TL) over middle-edge slots
        corner_weight = 1.40 if bk in ("BL", "BR", "TL", "TR") else 0.50
        side_weight = 1.20 if bk in ("BL", "TL") else 1.0
        score = presence * mad * med_conf * corner_weight * side_weight
        if score > best_score:
            best_score = score
            best_bk = bk

    if best_bk and best_bk in bucket_rects:
        return bucket_rects[best_bk], all_cam_boxes

    return None, all_cam_boxes


def detect_facecam_box(
    video_path: Path,
    start: float,
    duration: float,
    src_w: int,
    src_h: int,
    model_path: Path,
) -> tuple[int, int, int, int]:
    """Auto-detect primary stationary corner/edge facecam region (x, y, w, h)."""
    primary, _ = detect_facecam_regions(video_path, start, duration, src_w, src_h, model_path)
    if primary is not None:
        return primary
    fw = int(src_w * 0.24) & ~1
    fh = int(fw * 672 / 1080) & ~1
    return (0, src_h - max(64, fh), max(64, fw), max(64, fh))


def _box_overlaps_excluded(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    excluded: list[tuple[int, int, int, int]],
    src_w: int,
    src_h: int,
) -> bool:
    """Check if a candidate detection in source coords belongs to a stationary corner/edge cam or HUD icon."""
    cx = 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    bw = x2 - x1
    bh = y2 - y1
    # Reject tiny edge HUD portraits / minimap icons
    if (cx < src_w * 0.24 or cx > src_w * 0.76) and (bw * bh) < (src_w * src_h * 0.14):
        return True
    for ex, ey, ew, eh in excluded:
        pad = 24
        if (ex - pad) <= cx <= (ex + ew + pad) and (ey - pad) <= cy <= (ey + eh + pad):
            return True
    return False


def _segment_lock_cuts(
    targets: np.ndarray,
    cut_times: list[float],
    sample_fps: int,
    min_x: float,
    max_x: float,
    shift_thresh: float = 160.0,
    min_hold_sec: float = 0.75,
) -> list[tuple[float, float]]:
    """Lock crop X to the median per stable segment and hard-cut at scene/subject shifts (zero scrolling)."""
    n_in = len(targets)
    if n_in == 0:
        return [(0.0, float(np.clip(0.0, min_x, max_x)))]

    scene_bounds = sorted({0, n_in} | {max(1, min(n_in - 1, round(ct * sample_fps))) for ct in cut_times})
    min_hold = max(3, round(sample_fps * min_hold_sec))
    raw_segs: list[tuple[int, int]] = []

    for a, b in pairwise(scene_bounds):
        if b <= a:
            continue
        seg_start = a
        init_end = min(b, a + max(1, round(sample_fps * 0.5)))
        anchor = float(np.median(targets[a:init_end]))
        streak = 0
        for i in range(a, b):
            if abs(float(targets[i]) - anchor) > shift_thresh:
                streak += 1
                if streak >= min_hold:
                    split_i = max(seg_start + 1, i - min_hold + 1)
                    raw_segs.append((seg_start, split_i))
                    seg_start = split_i
                    look_end = min(b, split_i + min_hold)
                    anchor = float(np.median(targets[split_i:look_end]))
                    streak = 0
            else:
                streak = 0
        if seg_start < b:
            raw_segs.append((seg_start, b))

    merged: list[tuple[float, float]] = []
    for s0, s1 in raw_segs:
        t_sec = s0 / float(sample_fps)
        med_x = float(np.clip(np.median(targets[s0:s1]), min_x, max_x))
        if merged and abs(med_x - merged[-1][1]) < 60.0:
            continue
        merged.append((t_sec, med_x))

    if not merged:
        merged.append((0.0, float(np.clip(np.median(targets), min_x, max_x))))
    return merged


def plan_track_sendcmd(
    video_path: Path,
    start: float,
    duration: float,
    src_w: int,
    src_h: int,
    scenes: list[float],
    model_path: Path,
    sendcmd_path: Path,
    sample_fps: int = 20,
    output_fps: int = 60,
    exclude_boxes: list[tuple[int, int, int, int]] | None = None,
    primary_cam_box: tuple[int, int, int, int] | None = None,
    crop_w_override: int | None = None,
    crop_h_override: int | None = None,
    out_w: int = 1080,
    out_h: int = 1920,
    shift_thresh: float = 160.0,
    min_hold_sec: float = 0.75,
    model: Any = None,
) -> str:
    """Track central gameplay subject + motion salience, masking out corner cams, and emit 60fps sendcmd."""
    import torch
    from ultralytics import YOLO

    owns_model = model is None
    if owns_model:
        model = YOLO(str(model_path))
    else:
        model.predictor = None

    if exclude_boxes is None:
        detected_cam, exclude_boxes = detect_facecam_regions(video_path, start, duration, src_w, src_h, model_path, model=model)
        if primary_cam_box is None:
            primary_cam_box = detected_cam

    target_w = crop_w_override or round(src_h * out_w / out_h)
    target_w -= target_w % 2
    target_h = crop_h_override or src_h
    max_x = max(0, src_w - target_w)
    center_x = max_x // 2

    # Avoid showing the raw primary streamer webcam in the background when greenscreen overlay is active,
    # without restricting pans toward the opposite side of the screen.
    left_edge_max = 0
    right_edge_min = src_w
    if primary_cam_box is not None:
        px, _py, pw, _ph = primary_cam_box
        pcx = px + 0.5 * pw
        if pcx <= src_w * 0.32:
            left_edge_max = min(int(src_w * 0.25), max(0, px + pw))
        elif pcx >= src_w * 0.68:
            right_edge_min = max(int(src_w * 0.75), min(src_w, px))

    clean_min_x = float(max(0, left_edge_max))
    clean_max_x = float(min(max_x, max(left_edge_max + 120, right_edge_min - target_w)))
    if clean_max_x <= clean_min_x + 60:
        clean_min_x, clean_max_x = 0.0, float(max_x)
    clean_center_x = float(np.clip(center_x, clean_min_x, clean_max_x))

    pipe_w = 640
    pipe_h = round(src_h * (pipe_w / src_w))
    pipe_h -= pipe_h % 2
    scale_x = src_w / pipe_w
    scale_y = src_h / pipe_h

    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={sample_fps},scale={pipe_w}:{pipe_h}",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    frame_bytes = pipe_w * pipe_h * 3

    raw_xs: list[float] = []
    local_cuts = sorted(c - start for c in scenes if start < c < start + duration)
    cut_idx = 0
    frame_idx = 0
    locked_id: int | None = None
    lost_frames = 0
    max_lost_frames = max(1, int(sample_fps * 0.6))
    challenger_id: int | None = None
    challenger_streak = 0
    min_challenger_streak = max(2, int(sample_fps * 0.35))
    last_x = clean_center_x

    try:
        assert proc.stdout is not None
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((pipe_h, pipe_w, 3))
            t_rel = frame_idx / float(sample_fps)
            t_prev_rel = (frame_idx - 1) / float(sample_fps)
            while cut_idx < len(local_cuts) and local_cuts[cut_idx] <= t_rel:
                if frame_idx > 0 and local_cuts[cut_idx] > t_prev_rel:
                    model.predictor = None
                    locked_id = None
                    lost_frames = 0
                    challenger_id = None
                    challenger_streak = 0
                cut_idx += 1

            results = model.track(frame, persist=True, classes=[0, 2, 3, 7], verbose=False)
            chosen_x: float | None = None

            if results and results[0].boxes is not None and len(results[0].boxes) > 0:
                b = results[0].boxes
                boxes = b.xyxy.cpu().numpy()
                confs = b.conf.cpu().numpy()
                clss = b.cls.cpu().numpy().astype(int)
                ids = b.id.cpu().numpy().astype(int) if b.id is not None else np.arange(len(boxes))

                valid_mask = np.ones(len(boxes), dtype=bool)
                for bi in range(len(boxes)):
                    sx1 = float(boxes[bi, 0] * scale_x)
                    sy1 = float(boxes[bi, 1] * scale_y)
                    sx2 = float(boxes[bi, 2] * scale_x)
                    sy2 = float(boxes[bi, 3] * scale_y)
                    if _box_overlaps_excluded(sx1, sy1, sx2, sy2, exclude_boxes, src_w, src_h):
                        valid_mask[bi] = False

                if np.any(valid_mask):
                    v_indices = np.where(valid_mask)[0]
                    v_boxes = boxes[v_indices]
                    v_confs = confs[v_indices]
                    v_clss = clss[v_indices]
                    v_ids = ids[v_indices]

                    areas = (v_boxes[:, 2] - v_boxes[:, 0]) * (v_boxes[:, 3] - v_boxes[:, 1])
                    cls_weight = np.where(v_clss == 0, 1.5, 1.0)
                    cxs_norm = 0.5 * (v_boxes[:, 0] + v_boxes[:, 2]) / float(pipe_w)
                    # Center-gravity prior: prefer central gameplay targets over peripheral clutter
                    center_weight = np.clip(1.15 - 0.85 * np.abs(cxs_norm - 0.52), 0.35, 1.15)
                    scores = areas * v_confs * cls_weight * center_weight

                    best_local = int(np.argmax(scores))
                    best_id = int(v_ids[best_local])
                    if locked_id is not None and locked_id in v_ids:
                        lock_local = int(np.where(v_ids == locked_id)[0][0])
                        if best_id != locked_id and scores[best_local] > scores[lock_local] * 1.65:
                            if challenger_id == best_id:
                                challenger_streak += 1
                            else:
                                challenger_id = best_id
                                challenger_streak = 1
                            if challenger_streak >= min_challenger_streak:
                                locked_id = best_id
                                challenger_id = None
                                challenger_streak = 0
                            else:
                                best_local = lock_local
                        else:
                            challenger_id = None
                            challenger_streak = 0
                            best_local = lock_local
                        lost_frames = 0
                    else:
                        lost_frames += 1
                        if locked_id is None or lost_frames > max_lost_frames:
                            locked_id = best_id
                            lost_frames = 0
                            challenger_id = None
                            challenger_streak = 0

                    cx_src = 0.5 * (v_boxes[best_local, 0] + v_boxes[best_local, 2]) * scale_x
                    chosen_x = float(np.clip(cx_src - target_w * 0.5, clean_min_x, clean_max_x))

            # Hold steady when no central YOLO target is detected instead of drifting on optical flow
            if chosen_x is None:
                lost_frames += 1
                chosen_x = last_x

            last_x = float(np.clip(chosen_x, clean_min_x, clean_max_x))
            raw_xs.append(last_x)
            frame_idx += 1
    finally:
        rc = proc.wait()
        err_msg = proc.stderr.read().decode("utf-8", errors="replace").strip() if proc.stderr else ""
        if owns_model:
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        if rc != 0:
            raise RuntimeError(f"ffmpeg track decode failed (exit {rc}): {err_msg}")

    if not raw_xs:
        raw_xs = [clean_center_x]

    xs = np.array(raw_xs, dtype=np.float64)
    segments = _segment_lock_cuts(
        targets=xs,
        cut_times=local_cuts,
        sample_fps=sample_fps,
        min_x=clean_min_x,
        max_x=clean_max_x,
        shift_thresh=shift_thresh,
        min_hold_sec=min_hold_sec,
    )

    lines: list[str] = []
    for t_sec, x_val in segments:
        x_clamped = round(float(np.clip(x_val, 0.0, float(max_x))), 2)
        lines.append(f"{t_sec:.4f} crop@reframe x {x_clamped:.2f};")

    sendcmd_path.parent.mkdir(parents=True, exist_ok=True)
    sendcmd_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    init_x = round(float(np.clip(segments[0][1], 0.0, float(max_x))), 2)
    escaped_sendcmd = sendcmd_path.as_posix()
    for ch in ("\\", ":", "'", ",", ";", "[", "]", "="):
        escaped_sendcmd = escaped_sendcmd.replace(ch, f"\\{ch}")
    return f"sendcmd=f={escaped_sendcmd},crop@reframe={target_w}:{target_h}:{init_x:.2f}:0,scale={out_w}:{out_h},setsar=1"


def render_greenscreen_cutout(
    video_path: Path,
    start: float,
    duration: float,
    cam_box: tuple[int, int, int, int],
    seg_model_path: Path,
    output_mkv: Path,
    fps: int = 60,
    target_height: int = 430,
    batch_size: int = 32,
    seg_model: Any = None,
) -> Path:
    """Extract streamer from cam_box with YOLOv11-seg, apply EMA alpha smoothing + rim/shadow, write BGRA MKV."""
    import torch
    from ultralytics import YOLO

    cx, cy, cw, ch = cam_box
    scale = target_height / float(max(64, ch))
    out_w = max(64, round(cw * scale) & ~1)
    out_h = max(64, target_height & ~1)

    # Decode cropped ROI at full output FPS
    dec_cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={fps},crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{out_h}:flags=lanczos",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    output_mkv.parent.mkdir(parents=True, exist_ok=True)
    enc_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{out_w}x{out_h}", "-r", str(fps),
        "-i", "-",
        "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra",
        str(output_mkv),
    ]

    dec_proc = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    enc_proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    frame_bytes = out_w * out_h * 3

    owns_seg_model = seg_model is None
    if owns_seg_model:
        seg_model = YOLO(str(seg_model_path))
    imgsz = max(256, min(480, ((max(out_w, out_h) + 31) // 32) * 32))
    batch_size = max(1, int(batch_size))
    prev_mask: np.ndarray | None = None
    hold_count = 0
    max_hold = max(4, int(fps * 0.35))

    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    k_rim = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    y_anchor_shift: int | None = None

    def _process_batch(frames_bgr: list[np.ndarray]) -> None:
        nonlocal prev_mask, hold_count, y_anchor_shift
        if not frames_bgr:
            return
        preds = seg_model.predict(
            frames_bgr,
            classes=[0],
            conf=0.25,
            imgsz=imgsz,
            retina_masks=True,
            verbose=False,
        )
        assert enc_proc.stdin is not None
        for frame, res in zip(frames_bgr, preds):
            cur_mask: np.ndarray | None = None
            if res.masks is not None and len(res.masks.data) > 0:
                m_data = res.masks.data.cpu().numpy()
                boxes = res.boxes.xyxy.cpu().numpy()
                confs = res.boxes.conf.cpu().numpy()
                # Pick primary streamer mask inside ROI (largest * centered)
                areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
                cxs = 0.5 * (boxes[:, 0] + boxes[:, 2]) / float(out_w)
                center_w = 1.0 - 0.5 * np.abs(cxs - 0.5)
                best_i = int(np.argmax(areas * confs * center_w))
                raw_m = m_data[best_i]
                if raw_m.shape[0] != out_h or raw_m.shape[1] != out_w:
                    raw_m = cv2.resize(raw_m, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
                cur_mask = np.clip((raw_m - 0.25) / 0.50, 0.0, 1.0).astype(np.float32)

            if cur_mask is not None and float((cur_mask > 0.4).sum()) > (out_w * out_h * 0.02):
                support_u8 = ((cur_mask > 0.35).astype(np.uint8) * 255)
                support_u8 = cv2.morphologyEx(support_u8, cv2.MORPH_CLOSE, k_close)
                support_u8 = cv2.morphologyEx(support_u8, cv2.MORPH_OPEN, k_erode)
                cur_f = np.where(support_u8 > 0, cur_mask, 0.0).astype(np.float32)
                if prev_mask is not None:
                    smooth_m = 0.62 * cur_f + 0.38 * prev_mask
                else:
                    smooth_m = cur_f
                prev_mask = smooth_m
                hold_count = 0
            elif prev_mask is not None and hold_count < max_hold:
                smooth_m = prev_mask
                hold_count += 1
            else:
                smooth_m = np.zeros((out_h, out_w), dtype=np.float32)

            # Lock vertical shift once from first valid mask so streamer waist sits flush on bottom border
            if y_anchor_shift is None and float(smooth_m.sum()) > (out_w * out_h * 0.02):
                ys = np.where(smooth_m > 0.5)[0]
                if len(ys) > 0:
                    y_max = int(np.percentile(ys, 99))
                    y_anchor_shift = max(0, (out_h - 1) - y_max)

            shift_y = y_anchor_shift or 0
            if shift_y > 0:
                frame_s = np.zeros_like(frame)
                frame_s[shift_y:, :] = frame[: out_h - shift_y, :]
                mask_s = np.zeros_like(smooth_m)
                mask_s[shift_y:, :] = smooth_m[: out_h - shift_y, :]
            else:
                frame_s = frame
                mask_s = smooth_m

            bin_u8 = (mask_s >= 0.48).astype(np.uint8) * 255
            core_u8 = cv2.erode(bin_u8, k_erode, iterations=1)
            core_soft = cv2.GaussianBlur(core_u8.astype(np.float32) / 255.0, (0, 0), sigmaX=1.2, sigmaY=1.2)
            alpha_fg = np.clip(np.maximum(core_soft, mask_s * 0.80) * (mask_s > 0.12), 0.0, 1.0)

            # Subtle bright rim + drop shadow for separation over busy gameplay
            rim_u8 = cv2.dilate(bin_u8, k_rim, iterations=1)
            rim_alpha = cv2.GaussianBlur(rim_u8.astype(np.float32) / 255.0, (0, 0), sigmaX=1.6, sigmaY=1.6)
            rim_only = np.clip(rim_alpha - alpha_fg, 0.0, 1.0) * 0.55

            # Drop shadow shifted (+6px, +8px)
            sh_alpha = np.zeros_like(rim_alpha)
            sh_alpha[8:, 6:] = cv2.GaussianBlur(rim_u8[:-8, :-6].astype(np.float32) / 255.0, (0, 0), sigmaX=5.0, sigmaY=5.0) * 0.50
            sh_only = np.clip(sh_alpha * (1.0 - np.clip(alpha_fg + rim_only, 0.0, 1.0)), 0.0, 1.0)

            total_a = np.clip(alpha_fg + rim_only + sh_only, 0.0, 1.0)
            # Composite BGR: foreground person + subtle cool-white rim (R=240,G=248,B=255) + black shadow
            fg_f = frame_s.astype(np.float32)
            rim_color = np.array([255.0, 248.0, 240.0], dtype=np.float32)
            comp_bgr = (
                fg_f * alpha_fg[:, :, None]
                + rim_color[None, None, :] * rim_only[:, :, None]
            ) / np.maximum(total_a[:, :, None], 1e-4)
            comp_bgr = np.clip(comp_bgr, 0.0, 255.0).astype(np.uint8)

            bgra = np.dstack((comp_bgr, (total_a * 255.0).astype(np.uint8)))
            enc_proc.stdin.write(bgra.tobytes())

    try:
        assert dec_proc.stdout is not None
        batch: list[np.ndarray] = []
        while True:
            buf = dec_proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            fr = np.frombuffer(buf, dtype=np.uint8).reshape((out_h, out_w, 3)).copy()
            batch.append(fr)
            if len(batch) >= batch_size:
                _process_batch(batch)
                batch = []
        if batch:
            _process_batch(batch)
    finally:
        if enc_proc.stdin:
            enc_proc.stdin.close()
        dec_rc = dec_proc.wait()
        enc_rc = enc_proc.wait()
        dec_err = dec_proc.stderr.read().decode("utf-8", errors="replace").strip() if dec_proc.stderr else ""
        enc_err = enc_proc.stderr.read().decode("utf-8", errors="replace").strip() if enc_proc.stderr else ""
        if owns_seg_model:
            del seg_model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        if dec_rc != 0:
            raise RuntimeError(f"ffmpeg cutout decode failed (exit {dec_rc}): {dec_err}")
        if enc_rc != 0:
            raise RuntimeError(f"ffmpeg cutout encode failed (exit {enc_rc}): {enc_err}")

    return output_mkv
