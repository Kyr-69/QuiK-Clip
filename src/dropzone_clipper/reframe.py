"""9:16 layout modes: blur-stack, YOLO+ByteTrack sendcmd crop, split-stack, and rounded facecam PiP overlay."""

from __future__ import annotations

import gc
import math
import subprocess
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import gaussian_filter1d

from .hw import detect_torch_device
from .render import _escape_filter_path


def _finalize_popen(
    proc: subprocess.Popen[bytes],
    *,
    label: str,
    aborted: bool = False,
) -> None:
    """Safely close pipes, drain stderr before waiting, and terminate on abort to prevent pipe deadlocks."""
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    if proc.stdout is not None:
        try:
            proc.stdout.close()
        except OSError:
            pass
    if aborted and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
    err_msg = ""
    if proc.stderr is not None:
        try:
            err_msg = proc.stderr.read().decode("utf-8", errors="replace").strip()
        except OSError:
            err_msg = ""
        finally:
            try:
                proc.stderr.close()
            except OSError:
                pass
    rc = proc.wait()
    if not aborted and rc != 0:
        raise RuntimeError(f"{label} failed (exit {rc}): {err_msg}")


def build_blur_stack_filter(
    width: int = 1080,
    height: int = 1920,
    blur_radius: int = 36,
    blur_brightness: float = -0.16,
) -> str:
    """16:9 sharp center overlay with 2px frame over darkened, blurred 9:16 background."""
    fg_w = max(64, (width - 4) & ~1)
    fg_h = max(64, (height - 4) & ~1)
    return (
        "split=2[bg][fg];"
        f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},gblur=sigma={int(blur_radius)},eq=brightness={blur_brightness:.3f}[bg2];"
        f"[fg]scale={fg_w}:{fg_h}:force_original_aspect_ratio=decrease:flags=lanczos,pad=iw+4:ih+4:2:2:color=0x1E1E24[fg2];"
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
        game_chain = (
            f"[game]scale={width}:{game_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{game_h}[game2];"
        )
    return (
        "split=2[cam][game];"
        f"[cam]crop={cw}:{ch}:{cx}:{cy},hqdn3d=1.5:1.5:3:3,scale={width}:{cam_h}:force_original_aspect_ratio=increase:flags=lanczos+accurate_rnd+full_chroma_int,crop={width}:{cam_h}:(iw-{width})/2:(ih-{cam_h})/2,cas=strength=0.55[cam2];"
        + game_chain
        + f"[cam2][game2]vstack=inputs=2,drawbox=x=0:y={cam_h - 2}:w={width}:h=4:color=0x0B0B0D:t=fill,setsar=1"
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
        f"[top]crop={tw}:{th}:{tx}:{ty},scale={width}:{half_h}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{half_h}:(iw-{width})/2:(ih-{half_h})*0.20[top2];"
        f"[bot]crop={bw}:{bh}:{bx}:{by},scale={width}:{half_h}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{half_h}:(iw-{width})/2:(ih-{half_h})*0.20[bot2];"
        f"[top2][bot2]vstack=inputs=2,drawbox=x=0:y={half_h - 2}:w={width}:h=4:color=0x0B0B0D:t=fill,setsar=1"
    )


def detect_dual_cam_regions(
    video_path: Path,
    start: float,
    duration: float,
    src_w: int,
    src_h: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Detect side-by-side dual-cam split (e.g. Omegle) across 3 median-blended frames and trim bright UI bar."""
    frame_bytes = src_w * src_h * 3
    eff_dur = max(0.2, float(duration))
    sample_ts = [
        start + min(eff_dur * frac, max(0.0, eff_dur - 0.05))
        for frac in (0.2, 0.5, 0.8)
    ]
    grays: list[np.ndarray] = []
    for sample_t in sample_ts:
        cmd = [
            "ffmpeg", "-v", "quiet", "-ss", f"{sample_t:.3f}",
            "-i", str(video_path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
        ]
        try:
            res = subprocess.run(cmd, check=False, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
            if res.returncode == 0 and len(res.stdout) >= frame_bytes:
                fr = np.frombuffer(res.stdout[:frame_bytes], dtype=np.uint8).reshape((src_h, src_w, 3))
                grays.append(fr.mean(axis=2))
        except (OSError, subprocess.SubprocessError):
            continue

    content_h = src_h
    split_x = (src_w // 2) & ~1
    if grays:
        gray = np.median(np.stack(grays, axis=0), axis=0)
        # Trim uniform bright bottom UI bar (e.g., Omegle chat/controls below cams)
        row_means = gray.mean(axis=1)
        row_stds = gray.std(axis=1)
        for y in range(int(src_h * 0.55), src_h):
            if row_means[y] > 215.0 and row_stds[y] < 55.0:
                content_h = max(200, y & ~1)
                break
        # Refine vertical seam near center via column-gradient peak; fall back to src_w // 2 if weak
        lo = int(src_w * 0.45)
        hi = int(src_w * 0.55)
        col_prof = gray[:content_h, lo:hi].mean(axis=0)
        if len(col_prof) >= 2:
            grad = np.abs(np.diff(col_prof))
            if float(grad.max()) >= 8.0:
                seam_offset = int(np.argmax(grad))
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
    torch_dev = detect_torch_device()

    buckets: dict[str, list[tuple[float, float, float, float, float]]] = {
        "TL": [], "ML": [], "BL": [], "TR": [], "MR": [], "BR": []
    }
    frames_buf: list[np.ndarray] = []

    aborted = False
    try:
        try:
            assert proc.stdout is not None
            while True:
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                frame = np.frombuffer(buf, dtype=np.uint8).reshape((pipe_h, pipe_w, 3)).copy()
                frames_buf.append(frame)
        except Exception:
            aborted = True
            raise
        finally:
            _finalize_popen(proc, label="ffmpeg facecam decode", aborted=aborted)

        if frames_buf:
            batch_res = model.predict(frames_buf, classes=[0], conf=0.28, device=torch_dev, verbose=False)
            for item_res in batch_res:
                if item_res is None or item_res.boxes is None or len(item_res.boxes) == 0:
                    continue
                boxes = item_res.boxes.xyxy.cpu().numpy()
                confs = item_res.boxes.conf.cpu().numpy()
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
        if owns_model:
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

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
        # Middle-edge buckets (ML/MR) must hug the left/right side to count as a cam
        med = np.median(arr[:, :4], axis=0)
        if bk in ("ML", "MR") and (med[0] / float(pipe_w) > 0.12 and med[2] / float(pipe_w) < 0.88):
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

        # Snap padded crop inward to any strong persistent static webcam border (top/bottom + left/right)
        if arr_frames is not None:
            mean_f = arr_frames.mean(axis=0)
            px_lo = int(np.clip(round(x1_s / scale_x), 0, pipe_w - 4))
            px_hi = int(np.clip(round(x2_s / scale_x), px_lo + 4, pipe_w))
            ty_lo = int(np.clip(round(ry1 / scale_y) - 2, 0, pipe_h - 2))
            ty_hi = int(np.clip(round(y1_s / scale_y) + 2, ty_lo + 1, pipe_h - 1))
            if ty_hi > ty_lo:
                gy_top = np.abs(np.diff(mean_f[ty_lo : ty_hi + 1, px_lo:px_hi, :], axis=0)).mean(axis=(1, 2))
                if len(gy_top) > 0 and float(gy_top.max()) >= 12.0:
                    snap_y1 = int(round((ty_lo + int(np.argmax(gy_top)) + 1.5) * scale_y)) & ~1
                    if ry1 < snap_y1 <= ry2 - 64:
                        ry1 = snap_y1
            by_lo = int(np.clip(round(min(med[3], y2_s / scale_y)) - 12, 0, pipe_h - 2))
            by_hi = int(np.clip(round(ry2 / scale_y) + 2, by_lo + 1, pipe_h - 1))
            if by_hi > by_lo:
                gy_bot = np.abs(np.diff(mean_f[by_lo : by_hi + 1, px_lo:px_hi, :], axis=0)).mean(axis=(1, 2))
                if len(gy_bot) > 0 and float(gy_bot.max()) >= 12.0:
                    snap_y2 = int(round((by_lo + int(np.argmax(gy_bot)) - 0.5) * scale_y)) & ~1
                    if ry1 + 64 <= snap_y2 < ry2:
                        ry2 = snap_y2

            py_lo = int(np.clip(round(y1_s / scale_y), 0, pipe_h - 4))
            py_hi = int(np.clip(round(y2_s / scale_y), py_lo + 4, pipe_h))
            lx_lo = int(np.clip(round(rx1 / scale_x) - 2, 0, pipe_w - 2))
            lx_hi = int(np.clip(round(x1_s / scale_x) + 2, lx_lo + 1, pipe_w - 1))
            if lx_hi > lx_lo:
                gx_left = np.abs(np.diff(mean_f[py_lo:py_hi, lx_lo : lx_hi + 1, :], axis=1)).mean(axis=(0, 2))
                if len(gx_left) > 0 and float(gx_left.max()) >= 12.0:
                    snap_x1 = int(round((lx_lo + int(np.argmax(gx_left)) + 1.5) * scale_x)) & ~1
                    if rx1 < snap_x1 <= rx2 - 64:
                        rx1 = snap_x1
            rx_lo = int(np.clip(round(x2_s / scale_x) - 2, 0, pipe_w - 2))
            rx_hi = int(np.clip(round(rx2 / scale_x) + 2, rx_lo + 1, pipe_w - 1))
            if rx_hi > rx_lo:
                gx_right = np.abs(np.diff(mean_f[py_lo:py_hi, rx_lo : rx_hi + 1, :], axis=1)).mean(axis=(0, 2))
                if len(gx_right) > 0 and float(gx_right.max()) >= 12.0:
                    snap_x2 = int(round((rx_lo + int(np.argmax(gx_right)) - 0.5) * scale_x)) & ~1
                    if rx1 + 64 <= snap_x2 < rx2:
                        rx2 = snap_x2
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
    bw = max(0.0, x2 - x1)
    bh = max(0.0, y2 - y1)
    area_ratio = (bw * bh) / float(max(1, src_w * src_h))
    for ex, ey, ew, eh in excluded:
        pad = 24
        if (ex - pad) <= cx <= (ex + ew + pad) and (ey - pad) <= cy <= (ey + eh + pad):
            return True
    # Only reject tiny (<1.5%) corner-pinned HUD artifacts (or edge HUD icons when excluded cams exist)
    in_outer_x = cx < src_w * 0.24 or cx > src_w * 0.76
    in_corner_y = cy < src_h * 0.24 or cy > src_h * 0.76
    if in_outer_x and area_ratio < 0.015 and (bool(excluded) or in_corner_y):
        return True
    return False


def _smooth_track_trajectory(
    targets: np.ndarray,
    cut_times: list[float],
    sample_fps: int,
    min_x: float,
    max_x: float,
    shift_thresh: float = 160.0,
    min_hold_sec: float = 0.75,
    output_fps: int | None = None,
) -> list[tuple[float, float]]:
    """Smooth crop X trajectory within each scene using median+Gaussian denoise and a cinema fluid-head spring.

    Scene-cut resets are instantaneous (no panning across a cut); within each scene, tiny jitter is
    ignored inside the hysteresis deadzone, larger movements ease in/out smoothly with velocity and
    acceleration limits (zero overshoot), and curves optionally upsample to output_fps via PCHIP.
    """
    del min_hold_sec  # Kept in signature for compatibility with existing callers/config.
    n_in = len(targets)
    if n_in == 0:
        return [(0.0, float(np.clip(0.0, min_x, max_x)))]

    fps_eff = max(1, int(sample_fps))
    dt = 1.0 / float(fps_eff)
    scene_bounds = sorted({0, n_in} | {max(1, min(n_in - 1, round(ct * fps_eff))) for ct in cut_times})

    deadzone = max(28.0, min(64.0, shift_thresh * 0.30))
    settle_zone = deadzone * 0.32
    omega = 4.2  # Critically-damped angular frequency (~0.85s fluid-head glide, zero overshoot)
    max_speed = 480.0  # Velocity clamp in source px/sec
    max_accel = 1400.0  # Acceleration clamp in source px/sec^2
    max_step = max_speed * dt
    max_dv = max_accel * dt
    exp_f = math.exp(-omega * dt)

    out_fps_eff = int(output_fps) if output_fps is not None else None
    keyframes: list[tuple[float, float]] = []

    for a, b in pairwise(scene_bounds):
        if b <= a:
            continue
        seg = np.asarray(np.clip(targets[a:b], min_x, max_x), dtype=np.float64)
        seg_len = len(seg)

        # Per-scene rolling median + light Gaussian smooth to remove YOLO box jitter without crossing cuts
        half_win = max(1, round(fps_eff * 0.14))
        filtered = np.empty(seg_len, dtype=np.float64)
        for k in range(seg_len):
            lo = max(0, k - half_win)
            hi = min(seg_len, k + half_win + 1)
            filtered[k] = float(np.median(seg[lo:hi]))
        if seg_len >= 2:
            sigma = max(0.8, fps_eff * 0.08)
            filtered = np.clip(gaussian_filter1d(filtered, sigma=sigma, mode="nearest"), min_x, max_x)

        init_span = min(seg_len, max(1, round(fps_eff * 0.25)))
        cur_x = float(np.clip(np.median(filtered[:init_span]), min_x, max_x))
        goal_x = cur_x
        vel = 0.0
        tracking = False

        t_in = (a + np.arange(seg_len, dtype=np.float64)) / float(fps_eff)
        x_in = np.empty(seg_len, dtype=np.float64)
        x_in[0] = cur_x

        for k in range(1, seg_len):
            tgt = float(filtered[k])
            if not tracking:
                if abs(tgt - goal_x) > deadzone:
                    tracking = True
                    goal_x = tgt
            else:
                goal_x = tgt
                if abs(tgt - cur_x) <= settle_zone and abs(vel) < 30.0:
                    tracking = False

            err = cur_x - goal_x
            next_x = goal_x + (err + (vel + omega * err) * dt) * exp_f
            next_v = (vel - omega * (vel + omega * err) * dt) * exp_f

            dv = float(np.clip(next_v - vel, -max_dv, max_dv))
            clamped_v = float(np.clip(vel + dv, -max_speed, max_speed))
            if clamped_v != next_v:
                next_x = cur_x + 0.5 * (vel + clamped_v) * dt
                next_v = clamped_v

            step = next_x - cur_x
            if abs(step) > max_step:
                step = math.copysign(max_step, step)
                next_x = cur_x + step
                next_v = math.copysign(max_speed, step)

            cur_x = float(np.clip(next_x, min_x, max_x))
            vel = next_v if min_x < cur_x < max_x else 0.0
            x_in[k] = cur_x

        # Instantaneous reset at scene start (including t=0)
        t0 = float(t_in[0])
        x0_val = float(x_in[0])
        keyframes.append((t0, x0_val))
        last_emitted_x = x0_val

        if seg_len >= 2:
            if out_fps_eff is not None and out_fps_eff > fps_eff:
                pchip = PchipInterpolator(t_in, x_in)
                n_out = max(1, int(math.floor((t_in[-1] - t0) * out_fps_eff + 1e-9)))
                t_emit = t0 + np.arange(1, n_out + 1, dtype=np.float64) / float(out_fps_eff)
                if t_emit[-1] < t_in[-1] - 1e-6:
                    t_emit = np.append(t_emit, t_in[-1])
                x_emit = np.clip(pchip(t_emit), min_x, max_x)
            else:
                t_emit = t_in[1:]
                x_emit = x_in[1:]

            for t_val, x_val in zip(t_emit, x_emit):
                xf = float(x_val)
                if abs(xf - last_emitted_x) >= 0.25:
                    keyframes.append((float(t_val), xf))
                    last_emitted_x = xf

    if not keyframes:
        keyframes.append((0.0, float(np.clip(np.median(targets), min_x, max_x))))
    return keyframes


def build_punch_zoom_keyframes(
    duration: float,
    audio_bins: list[dict[str, float]] | None,
    clip_start: float = 0.0,
    peak_zoom: float = 1.14,
    max_zooms: int = 3,
    min_gap_sec: float = 5.0,
    output_fps: int = 30,
) -> list[tuple[float, float]]:
    """Build smooth cosine-eased (t_sec, zoom) punch-in keyframes on clip audio-peak spikes."""
    if not audio_bins or duration <= 1.3 or peak_zoom <= 1.0 or max_zooms <= 0:
        return []

    clip_end = clip_start + duration
    clip_bins: list[tuple[float, float]] = []
    for b in audio_bins:
        if "t" not in b or "db" not in b:
            continue
        t_abs = float(b["t"])
        db = float(b["db"])
        if clip_start <= t_abs <= clip_end and math.isfinite(db):
            clip_bins.append((t_abs - clip_start, db))

    if len(clip_bins) < 2:
        return []

    dbs = np.array([db for _, db in clip_bins], dtype=np.float64)
    raw_med = float(np.median(dbs))
    active = dbs[dbs > max(-55.0, raw_med - 25.0)]
    if active.size < 4:
        active = dbs
    a_med = float(np.median(active))
    a_max = float(np.max(active))
    dyn_range = a_max - a_med
    if dyn_range < 2.0:
        return []

    mad = float(np.median(np.abs(active - a_med))) * 1.4826
    thresh = min(
        max(a_med + max(1.25 * mad, 1.5), float(np.percentile(active, 85))),
        a_max - 0.1,
    )
    lo_t = 0.5
    hi_t = duration - 0.8
    if hi_t < lo_t:
        return []

    candidates = [
        (t_rel, db)
        for t_rel, db in clip_bins
        if lo_t <= t_rel <= hi_t and db > thresh
    ]
    if not candidates:
        return []

    candidates.sort(key=lambda item: (-item[1], item[0]))
    peaks: list[float] = []
    for t_rel, _db in candidates:
        if all(abs(t_rel - p) >= min_gap_sec for p in peaks):
            peaks.append(t_rel)
            if len(peaks) >= max_zooms:
                break

    if not peaks:
        return []

    peaks.sort()
    ramp_in = 0.25
    hold = 0.55
    ramp_out = 0.45
    pulses: list[tuple[float, float, float, float]] = []
    for tp in peaks:
        t0 = max(0.0, tp - ramp_in)
        t1 = tp
        t2 = t1 + hold
        t3 = t2 + ramp_out
        pulses.append((t0, t1, t2, t3))

    def _eval_zoom(t_val: float) -> float:
        z = 1.0
        for t0, t1, t2, t3 in pulses:
            if t0 < t_val < t1 and t1 > t0:
                u = (t_val - t0) / (t1 - t0)
                val = 1.0 + (peak_zoom - 1.0) * 0.5 * (1.0 - math.cos(math.pi * u))
            elif t1 <= t_val <= t2:
                val = peak_zoom
            elif t2 < t_val < t3 and t3 > t2:
                u = (t_val - t2) / (t3 - t2)
                val = 1.0 + (peak_zoom - 1.0) * 0.5 * (1.0 + math.cos(math.pi * u))
            else:
                val = 1.0
            if val > z:
                z = val
        return z

    fps_eff = max(1, int(output_fps))
    dt = 1.0 / float(fps_eff)
    raw_ts: list[float] = [0.0]
    for t0, t1, t2, t3 in pulses:
        win_end = min(duration, t3)
        raw_ts.append(t0)
        k = 1
        while True:
            tk = t0 + k * dt
            if tk >= win_end - 1e-6:
                break
            raw_ts.append(tk)
            k += 1
        for anchor in (t1, t2, win_end):
            if 0.0 <= anchor <= duration:
                raw_ts.append(anchor)

    raw_ts.sort()
    dedup_ts: list[float] = []
    for t_val in raw_ts:
        if not dedup_ts or (t_val - dedup_ts[-1]) >= 1e-4:
            dedup_ts.append(t_val)

    return [(round(t_val, 4), round(_eval_zoom(t_val), 5)) for t_val in dedup_ts]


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
    audio_bins: list[dict[str, float]] | None = None,
    punch_zoom: bool = False,
    punch_zoom_factor: float = 1.14,
) -> str:
    """Track central gameplay subject + motion salience, masking out corner cams, and emit 60fps sendcmd."""
    import torch
    from ultralytics import YOLO

    owns_model = model is None
    if owns_model:
        model = YOLO(str(model_path))
    torch_dev = detect_torch_device()

    if exclude_boxes is None:
        detected_cam, exclude_boxes = detect_facecam_regions(video_path, start, duration, src_w, src_h, model_path, model=model)
        if primary_cam_box is None:
            primary_cam_box = detected_cam
    # Reset predictor after facecam detection (and before tracking) so ByteTrack starts cleanly
    model.predictor = None

    target_w = crop_w_override or round(src_h * out_w / out_h)
    target_w = min(src_w & ~1, target_w - (target_w % 2))
    target_h = crop_h_override or src_h
    max_x = max(0, src_w - target_w)
    center_x = max_x // 2

    # Avoid showing the raw primary streamer webcam in the background when pip/greenscreen overlay is active,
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

    aborted = False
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
                    pred = getattr(model, "predictor", None)
                    trackers = getattr(pred, "trackers", None) if pred is not None else None
                    if trackers:
                        for trk in trackers:
                            if hasattr(trk, "reset"):
                                trk.reset()
                    else:
                        model.predictor = None
                    locked_id = None
                    lost_frames = 0
                    challenger_id = None
                    challenger_streak = 0
                cut_idx += 1

            results = model.track(frame, persist=True, classes=[0, 2, 3, 7], device=torch_dev, verbose=False)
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
    except Exception:
        aborted = True
        raise
    finally:
        try:
            _finalize_popen(proc, label="ffmpeg track decode", aborted=aborted)
        finally:
            if owns_model:
                del model
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

    if not raw_xs:
        raw_xs = [clean_center_x]

    xs = np.array(raw_xs, dtype=np.float64)
    segments = _smooth_track_trajectory(
        targets=xs,
        cut_times=local_cuts,
        sample_fps=sample_fps,
        min_x=clean_min_x,
        max_x=clean_max_x,
        shift_thresh=shift_thresh,
        min_hold_sec=min_hold_sec,
        output_fps=output_fps,
    )

    zoom_kfs = (
        build_punch_zoom_keyframes(
            duration=duration,
            audio_bins=audio_bins,
            clip_start=start,
            peak_zoom=punch_zoom_factor,
            output_fps=output_fps,
        )
        if punch_zoom and audio_bins
        else []
    )

    lines: list[str] = []
    if zoom_kfs:
        seg_ts = [t for t, _ in segments]
        seg_xs = [x for _, x in segments]
        z_ts = np.array([t for t, _ in zoom_kfs], dtype=np.float64)
        z_vals = np.array([z for _, z in zoom_kfs], dtype=np.float64)

        def _interp_x(t_val: float) -> float:
            if t_val <= seg_ts[0]:
                return seg_xs[0]
            if t_val >= seg_ts[-1]:
                return seg_xs[-1]
            idx = bisect_right(seg_ts, t_val)
            t0, x0 = seg_ts[idx - 1], seg_xs[idx - 1]
            t1, x1 = seg_ts[idx], seg_xs[idx]
            if abs(t_val - t0) <= 1e-6 or any(t0 < c <= t1 + 1e-6 for c in local_cuts):
                return x0
            return x0 + (x1 - x0) * ((t_val - t0) / max(1e-9, t1 - t0))

        merged_raw = sorted(
            t for t in (*seg_ts, *(float(t) for t in z_ts))
            if 0.0 <= t <= duration + 1e-6
        )
        merged_ts: list[float] = []
        for t_val in merged_raw:
            if not merged_ts or (t_val - merged_ts[-1]) >= 1e-4:
                merged_ts.append(t_val)

        max_even_w = max(2, src_w & ~1)
        max_even_h = max(2, src_h & ~1)
        for t_sec in merged_ts:
            x_val = float(np.clip(_interp_x(t_sec), 0.0, float(max_x)))
            z = max(1.0, float(np.interp(t_sec, z_ts, z_vals, left=1.0, right=1.0)))
            zw = max(64, min(max_even_w, int(round(target_w / z)) & ~1))
            zh = max(64, min(max_even_h, int(round(target_h / z)) & ~1))
            cx = x_val + target_w * 0.5
            cy = target_h * 0.5
            zx = round(float(np.clip(cx - zw * 0.5, 0.0, float(max(0, src_w - zw)))), 2)
            zy = round(float(np.clip(cy - zh * 0.5, 0.0, float(max(0, src_h - zh)))), 2)
            lines.append(f"{t_sec:.4f} crop@reframe w {zw};")
            lines.append(f"{t_sec:.4f} crop@reframe h {zh};")
            lines.append(f"{t_sec:.4f} crop@reframe x {zx:.2f};")
            lines.append(f"{t_sec:.4f} crop@reframe y {zy:.2f};")
    else:
        for t_sec, x_val in segments:
            x_clamped = round(float(np.clip(x_val, 0.0, float(max_x))), 2)
            lines.append(f"{t_sec:.4f} crop@reframe x {x_clamped:.2f};")

    sendcmd_path.parent.mkdir(parents=True, exist_ok=True)
    sendcmd_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    init_x = round(float(np.clip(segments[0][1], 0.0, float(max_x))), 2)
    escaped_sendcmd = _escape_filter_path(sendcmd_path)
    return f"sendcmd=f={escaped_sendcmd},crop@reframe={target_w}:{target_h}:{init_x:.2f}:0:exact=1,scale={out_w}:{out_h}:flags=lanczos,setsar=1"


def _rounded_rect_sdf(
    width: int,
    height: int,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
) -> np.ndarray:
    """Analytical signed distance field for an axis-aligned rounded rectangle (negative inside)."""
    hx = max(1.0, (x1 - x0) * 0.5)
    hy = max(1.0, (y1 - y0) * 0.5)
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    r = float(np.clip(radius, 0.0, min(hx, hy) - 0.5))
    px = np.arange(width, dtype=np.float32) + 0.5
    py = np.arange(height, dtype=np.float32) + 0.5
    qx = np.abs(px[None, :] - cx) - (hx - r)
    qy = np.abs(py[:, None] - cy) - (hy - r)
    outside = np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))
    inside = np.minimum(np.maximum(qx, qy), 0.0)
    return outside + inside - r


def _build_pip_masks(
    cam_box: tuple[int, int, int, int],
    target_height: int = 430,
) -> dict[str, Any]:
    """Compute smoothstep-AA rounded-rect geometry, dual-layer studio bezel, and dual-stage shadow masks."""
    cx, cy, cw, ch = cam_box
    eff_target_h = min(int(target_height), max(280, round(max(64, ch) * 1.42)))
    scale = eff_target_h / float(max(64, ch))
    out_w = max(64, round(cw * scale) & ~1)
    out_h = max(64, eff_target_h & ~1)

    pad_left = 20
    pad_top = 16
    pad_right = 20
    pad_bottom = 34
    canvas_w = (out_w + pad_left + pad_right) & ~1
    canvas_h = (out_h + pad_top + pad_bottom) & ~1

    corner_radius = min(28.0, out_w * 0.20, out_h * 0.20)
    outer_rim_bgr = np.array([13.0, 11.0, 11.0], dtype=np.float32)  # #0B0B0D matte dark hairline
    inner_rim_bgr = np.array([245.0, 244.0, 244.0], dtype=np.float32)  # Cool off-white glass sheen
    shadow_bgr = np.array([8.0, 8.0, 10.0], dtype=np.float32)

    x0 = float(pad_left) + 0.5
    y0 = float(pad_top) + 0.5
    x1 = float(pad_left + out_w) - 0.5
    y1 = float(pad_top + out_h) - 0.5

    def _smoothstep_aa(dist: np.ndarray) -> np.ndarray:
        t = np.clip((0.625 - dist) / 1.25, 0.0, 1.0)
        return (t * t * (3.0 - 2.0 * t)).astype(np.float32)

    sdf = _rounded_rect_sdf(canvas_w, canvas_h, x0, y0, x1, y1, corner_radius)
    box_alpha = _smoothstep_aa(sdf)
    mid_alpha = _smoothstep_aa(sdf + 1.5)
    inner_alpha = _smoothstep_aa(sdf + 3.0)

    outer_rim_cov = np.clip(box_alpha - mid_alpha, 0.0, 1.0)
    inner_rim_cov = np.clip(mid_alpha - inner_alpha, 0.0, 1.0)

    py = np.arange(canvas_h, dtype=np.float32) + 0.5
    v_grad = np.clip((py - y0) / max(1.0, y1 - y0), 0.0, 1.0)
    inner_rim_opacity = (0.42 + (0.16 - 0.42) * v_grad)[:, None]

    outer_rim_a = outer_rim_cov * np.float32(0.80)
    inner_rim_a = inner_rim_cov * inner_rim_opacity
    cam_a = np.clip(box_alpha - outer_rim_a - inner_rim_a, 0.0, 1.0)

    sdf_sh1 = _rounded_rect_sdf(canvas_w, canvas_h, x0, y0 + 2.5, x1, y1 + 2.5, corner_radius)
    sh1_raw = _smoothstep_aa(sdf_sh1)
    s1 = np.clip(
        cv2.GaussianBlur(sh1_raw, (0, 0), sigmaX=3.5, sigmaY=3.5, borderType=cv2.BORDER_CONSTANT) * 0.38,
        0.0,
        1.0,
    )

    sdf_sh2 = _rounded_rect_sdf(canvas_w, canvas_h, x0, y0 + 9.0, x1, y1 + 9.0, corner_radius)
    sh2_raw = _smoothstep_aa(sdf_sh2)
    s2 = np.clip(
        cv2.GaussianBlur(sh2_raw, (0, 0), sigmaX=13.0, sigmaY=13.0, borderType=cv2.BORDER_CONSTANT) * 0.34,
        0.0,
        1.0,
    )

    sh_combined = 1.0 - (1.0 - s1) * (1.0 - s2)
    sh_only = np.clip(sh_combined * (1.0 - box_alpha), 0.0, 1.0)

    static_premul = (
        inner_rim_a[:, :, None] * inner_rim_bgr[None, None, :]
        + outer_rim_a[:, :, None] * outer_rim_bgr[None, None, :]
        + sh_only[:, :, None] * shadow_bgr[None, None, :]
    )
    return {
        "cx": cx,
        "cy": cy,
        "cw": cw,
        "ch": ch,
        "out_w": out_w,
        "out_h": out_h,
        "canvas_w": canvas_w,
        "canvas_h": canvas_h,
        "pad_left": pad_left,
        "pad_top": pad_top,
        "box_alpha": box_alpha,
        "cam_a": cam_a,
        "outer_rim_a": outer_rim_a,
        "inner_rim_a": inner_rim_a,
        "sh_only": sh_only,
        "static_premul": static_premul,
    }


def render_pip_overlay_assets(
    cam_box: tuple[int, int, int, int],
    work_dir: Path,
    stem: str,
    target_height: int = 430,
) -> dict[str, Any]:
    """Generate static grayscale rounded-rect alpha PNG + BGRA studio bezel/shadow PNG for single-pass FFmpeg PiP."""
    work_dir.mkdir(parents=True, exist_ok=True)
    m = _build_pip_masks(cam_box, target_height=target_height)

    box_alpha_u8 = np.clip(np.round(m["box_alpha"] * 255.0), 0.0, 255.0).astype(np.uint8)
    bezel_a = np.clip(m["outer_rim_a"] + m["inner_rim_a"] + m["sh_only"], 0.0, 1.0)
    inv_bezel_a = np.where(bezel_a > 1e-5, 1.0 / np.maximum(bezel_a, 1e-5), 0.0).astype(np.float32)
    bezel_straight = m["static_premul"] * inv_bezel_a[:, :, None]

    bezel_bgra = np.zeros((m["canvas_h"], m["canvas_w"], 4), dtype=np.uint8)
    bezel_bgra[:, :, :3] = np.clip(np.round(bezel_straight), 0.0, 255.0).astype(np.uint8)
    bezel_bgra[:, :, 3] = np.clip(np.round(bezel_a * 255.0), 0.0, 255.0).astype(np.uint8)

    alpha_png = work_dir / f"{stem}_pip_alpha.png"
    bezel_png = work_dir / f"{stem}_pip_bezel.png"
    if not cv2.imwrite(str(alpha_png), box_alpha_u8):
        raise RuntimeError(f"Failed to write PiP alpha PNG: {alpha_png}")
    if not cv2.imwrite(str(bezel_png), bezel_bgra):
        raise RuntimeError(f"Failed to write PiP bezel PNG: {bezel_png}")

    return {
        "alpha_png": alpha_png,
        "bezel_png": bezel_png,
        "cx": m["cx"],
        "cy": m["cy"],
        "cw": m["cw"],
        "ch": m["ch"],
        "out_w": m["out_w"],
        "out_h": m["out_h"],
        "canvas_w": m["canvas_w"],
        "canvas_h": m["canvas_h"],
        "pad_left": m["pad_left"],
        "pad_top": m["pad_top"],
    }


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
    """Render a clean rounded-rectangle facecam PiP overlay (pip / legacy greenscreen mode; studio dual bezel + dual-stage shadow) to BGRA FFV1 MKV."""
    del seg_model_path, batch_size, seg_model  # Signature kept compatible; static mask needs no YOLO-seg.

    m = _build_pip_masks(cam_box, target_height=target_height)
    cx, cy, cw, ch = m["cx"], m["cy"], m["cw"], m["ch"]
    out_w, out_h = m["out_w"], m["out_h"]
    canvas_w, canvas_h = m["canvas_w"], m["canvas_h"]
    pad_left, pad_top = m["pad_left"], m["pad_top"]

    # Premultiplied composite (cam + inner rim + outer rim + shadow) cleanly un-premultiplied by total_a
    total_a = np.clip(m["box_alpha"] + m["sh_only"], 0.0, 1.0)
    alpha_u8 = np.clip(np.round(total_a * 255.0), 0.0, 255.0).astype(np.uint8)
    inv_a = np.where(total_a > 1e-5, 1.0 / np.maximum(total_a, 1e-5), 0.0).astype(np.float32)
    static_straight = m["static_premul"] * inv_a[:, :, None]

    y_slice = slice(pad_top, pad_top + out_h)
    x_slice = slice(pad_left, pad_left + out_w)
    roi_cam_gain = (m["cam_a"] * inv_a)[y_slice, x_slice, None].astype(np.float32)
    roi_static_add = static_straight[y_slice, x_slice, :].astype(np.float32)

    # Decode cropped webcam ROI at full output FPS
    dec_cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={fps},crop={cw}:{ch}:{cx}:{cy},hqdn3d=1.5:1.5:3:3,scale={out_w}:{out_h}:flags=lanczos+accurate_rnd+full_chroma_int,cas=strength=0.50",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    output_mkv.parent.mkdir(parents=True, exist_ok=True)
    enc_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{canvas_w}x{canvas_h}", "-r", str(fps),
        "-i", "-",
        "-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgra",
        str(output_mkv),
    ]

    dec_proc = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    enc_proc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    frame_bytes = out_w * out_h * 3

    bgra = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
    bgra[:, :, :3] = np.clip(np.round(static_straight), 0.0, 255.0).astype(np.uint8)
    bgra[:, :, 3] = alpha_u8

    aborted = False
    try:
        assert dec_proc.stdout is not None
        assert enc_proc.stdin is not None
        while True:
            buf = dec_proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            fr = np.frombuffer(buf, dtype=np.uint8).reshape((out_h, out_w, 3)).astype(np.float32)
            comp = fr * roi_cam_gain + roi_static_add
            bgra[y_slice, x_slice, :3] = np.clip(comp, 0.0, 255.0).astype(np.uint8)
            enc_proc.stdin.write(bgra.tobytes())
    except Exception:
        aborted = True
        raise
    finally:
        dec_err: Exception | None = None
        try:
            _finalize_popen(enc_proc, label="ffmpeg cutout encode", aborted=aborted)
        except Exception as exc:
            dec_err = exc
        try:
            _finalize_popen(dec_proc, label="ffmpeg cutout decode", aborted=aborted or (dec_err is not None))
        except Exception as exc:
            if dec_err is None:
                dec_err = exc
        if dec_err is not None and not aborted:
            raise dec_err

    return output_mkv


render_pip_overlay = render_greenscreen_cutout
