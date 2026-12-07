"""Unit tests for v3.3 opening / start-of-clip motion tracking fixes."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import dropzone_clipper.reframe as reframe_mod
from dropzone_clipper.reframe import (
    _resolve_scene_track_targets,
    _smooth_track_trajectory,
    plan_track_sendcmd,
)


def test_opening_consensus_beats_frame0_transient_ghost_without_whip_pan() -> None:
    """Offline look-ahead consensus locks onto the sustained subject instead of a high-score frame-0 ghost."""
    fps = 20

    # Variant A: frame 0 has both a high-scoring transient ghost (id=99 at x=150) and the real subject (id=7 at x=920)
    cands_both: list[list[tuple[int | None, float, float]]] = [
        [(99, 150.0, 950.0), (7, 920.0, 500.0)],
        *[[(7, 920.0, 500.0)] for _ in range(30)],
    ]
    xs_both = _resolve_scene_track_targets(
        frame_candidates=cands_both,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert len(xs_both) == len(cands_both)
    assert np.allclose(xs_both, 920.0)

    # Variant B: frame 0 has ONLY the transient ghost (id=99 at x=150); real subject (id=7 at x=920) starts on frame 1
    cands_ghost_only: list[list[tuple[int | None, float, float]]] = [
        [(99, 150.0, 950.0)],
        *[[(7, 920.0, 500.0)] for _ in range(30)],
    ]
    xs_ghost = _resolve_scene_track_targets(
        frame_candidates=cands_ghost_only,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert xs_ghost[0] == pytest.approx(920.0)
    assert np.allclose(xs_ghost, 920.0)

    # Multi-scene: a second scene after a cut at frame 20 runs its own independent opening consensus
    cands_two_scenes: list[list[tuple[int | None, float, float]]] = [
        *[[(7, 920.0, 500.0)] for _ in range(20)],
        [(88, 1100.0, 990.0), (12, 240.0, 480.0)],
        *[[(12, 240.0, 480.0)] for _ in range(19)],
    ]
    xs_two = _resolve_scene_track_targets(
        frame_candidates=cands_two_scenes,
        cut_frames=[20],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert np.allclose(xs_two[:20], 920.0)
    assert np.allclose(xs_two[20:], 240.0)


def test_leading_miss_backfill_and_brief_midscene_dropout_bridge() -> None:
    """Leading missed detections backfill to the opening subject; brief mid-scene dropouts interpolate linearly."""
    fps = 20
    # Frames 0..10 missed ([]), subject detected at x=980 from frame 11 onward
    cands: list[list[tuple[int | None, float, float]]] = [
        *[[] for _ in range(11)],
        *[[(7, 980.0, 600.0)] for _ in range(25)],
    ]
    xs = _resolve_scene_track_targets(
        frame_candidates=cands,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
        lead_backfill_sec=2.0,
    )
    assert xs[0] == pytest.approx(980.0)
    assert np.allclose(xs[:11], 980.0)
    assert np.allclose(xs[11:], 980.0)

    # Beyond lead_backfill_sec (2.5s = 50 missed frames > 40): do NOT backfill past cap
    cands_long_miss: list[list[tuple[int | None, float, float]]] = [
        *[[] for _ in range(50)],
        *[[(7, 980.0, 600.0)] for _ in range(15)],
    ]
    xs_long = _resolve_scene_track_targets(
        frame_candidates=cands_long_miss,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
        lead_backfill_sec=2.0,
    )
    assert xs_long[0] == pytest.approx(656.0)
    assert xs_long[50] == pytest.approx(980.0)

    # Brief mid-scene dropout (3 missed frames = 0.15s <= 0.4s) with same locked_id=7 recovering: linear ramp
    cands_dropout: list[list[tuple[int | None, float, float]]] = [
        *[[(7, 400.0, 500.0)] for _ in range(10)],
        [],
        [],
        [],
        *[[(7, 480.0, 500.0)] for _ in range(10)],
    ]
    xs_drop = _resolve_scene_track_targets(
        frame_candidates=cands_dropout,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert xs_drop[9] == pytest.approx(400.0)
    assert xs_drop[10] == pytest.approx(420.0)
    assert xs_drop[11] == pytest.approx(440.0)
    assert xs_drop[12] == pytest.approx(460.0)
    assert xs_drop[13] == pytest.approx(480.0)


def test_bytetrack_none_id_on_frame0_bridges_spatially_to_confirmed_track() -> None:
    """Frame-0 detections with track_id=None match the confirmed track spatially instead of jumping or inventing IDs."""
    fps = 20
    # Frame 0 has unconfirmed ByteTrack detections (id=None): a high-score far distractor at x=180
    # and the true subject at x=915; frames 1..20 confirm track_id=7 at x=925.
    cands: list[list[tuple[int | None, float, float]]] = [
        [(None, 180.0, 900.0), (None, 915.0, 420.0)],
        *[[(7, 925.0, 600.0)] for _ in range(20)],
    ]
    xs = _resolve_scene_track_targets(
        frame_candidates=cands,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert xs[0] == pytest.approx(915.0)
    assert xs[1] == pytest.approx(925.0)
    assert np.allclose(xs[1:], 925.0)

    # Single None detection on frame 0 matching confirmed track_id=7 on frame 1
    cands_single: list[list[tuple[int | None, float, float]]] = [
        [(None, 920.0, 500.0)],
        *[[(7, 925.0, 600.0)] for _ in range(15)],
    ]
    xs_single = _resolve_scene_track_targets(
        frame_candidates=cands_single,
        cut_frames=[],
        sample_fps=fps,
        fallback_x=656.0,
        max_lost_frames=12,
        min_challenger_streak=7,
    )
    assert xs_single[0] == pytest.approx(920.0)
    assert xs_single[1] == pytest.approx(925.0)


def test_velocity_matched_opening_lead_in_vs_stationary_jitter_lock() -> None:
    """Steadily panning subject moves immediately at t=0; stationary +/-10px jitter stays locked dead-still."""
    fps = 20
    n_frames = 60  # 3.0s

    # 1. Steadily panning subject at 220 px/s starting from x=200
    t_arr = np.arange(n_frames, dtype=np.float64) / float(fps)
    pan_targets = 200.0 + 220.0 * t_arr
    kfs_pan = _smooth_track_trajectory(
        targets=pan_targets,
        cut_times=[],
        sample_fps=fps,
        min_x=0.0,
        max_x=1300.0,
        output_fps=20,
    )
    # Immediate smooth motion right from t=0 (not stalled inside deadzone for 0.4s)
    early_pan = [(t, x) for t, x in kfs_pan if t <= 0.30 + 1e-6]
    assert len(early_pan) >= 5
    early_xs = [x for _, x in early_pan]
    assert early_pan[1][0] <= 0.10 + 1e-6
    assert early_xs[1] - early_xs[0] >= 1.0
    assert early_xs[-1] - early_xs[0] >= 10.0
    # Strictly monotonic positive progression across opening lead-in (no reversal or lurch)
    for x0, x1 in zip(early_xs, early_xs[1:], strict=False):
        assert x1 > x0

    # 2. Stationary subject at x=500 with +/-10px frame-to-frame jitter
    jitter_targets = 500.0 + np.array([(-1) ** i * 10.0 for i in range(n_frames)], dtype=np.float64)
    kfs_static = _smooth_track_trajectory(
        targets=jitter_targets,
        cut_times=[],
        sample_fps=fps,
        min_x=0.0,
        max_x=1300.0,
        output_fps=20,
    )
    assert len(kfs_static) == 1
    assert kfs_static[0][0] == pytest.approx(0.0)
    assert abs(kfs_static[0][1] - 500.0) <= 10.0


class _FakeTensor:
    def __init__(self, arr: np.ndarray) -> None:
        self._arr = np.asarray(arr)

    def cpu(self) -> "_FakeTensor":
        return self

    def numpy(self) -> np.ndarray:
        return self._arr


class _FakeBoxes:
    def __init__(
        self,
        xyxy: list[list[float]],
        confs: list[float],
        clss: list[int],
        ids: list[int] | None,
    ) -> None:
        self.xyxy = _FakeTensor(np.array(xyxy, dtype=np.float32))
        self.conf = _FakeTensor(np.array(confs, dtype=np.float32))
        self.cls = _FakeTensor(np.array(clss, dtype=np.float32))
        self.id = _FakeTensor(np.array(ids, dtype=np.float32)) if ids is not None else None

    def __len__(self) -> int:
        return int(self.xyxy.numpy().shape[0])


class _FakeResult:
    def __init__(self, boxes: _FakeBoxes | None) -> None:
        self.boxes = boxes


def test_plan_track_sendcmd_ignores_micro_cuts_near_edges_but_keeps_midclip_cut(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Micro-cuts within 0.35s of clip start/end are ignored on a 10s clip, while a real 4.0s cut snaps."""
    sample_fps = 10
    duration = 10.0
    total_frames = int(round(duration * sample_fps))
    src_w, src_h = 1920, 1080
    pipe_w = 640
    pipe_h = round(src_h * (pipe_w / src_w))
    pipe_h -= pipe_h % 2
    frame_bytes = pipe_w * pipe_h * 3
    raw_stream = b"\x00" * (frame_bytes * total_frames)

    class _FakeProc:
        def __init__(self) -> None:
            self.stdin = None
            self.stdout = io.BytesIO(raw_stream)
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    reset_frames: list[int] = []

    class _FakeTracker:
        def __init__(self, owner: "_FakeModel") -> None:
            self._owner = owner

        def reset(self) -> None:
            reset_frames.append(self._owner.calls)

    class _FakePredictor:
        def __init__(self, owner: "_FakeModel") -> None:
            self.trackers = [_FakeTracker(owner)]

    class _FakeModel:
        def __init__(self) -> None:
            self.calls = 0
            self.predictor: Any = _FakePredictor(self)

        def track(self, frame: np.ndarray, **_kw: Any) -> list[_FakeResult]:
            idx = self.calls
            self.calls += 1
            if self.predictor is None:
                self.predictor = _FakePredictor(self)
            # Scene 1 (frames 0..39, t=0.0..3.9s):
            # - frames 0..1 (before spurious micro-cut at 0.15s): flash-frame transient ghost at left (x~100 pipe px)
            # - frames 2..39: sustained subject at right (x~500 pipe px -> src_x=1500 -> crop_x=1196)
            # Scene 2 (frames 40..99, t=4.0..9.9s): subject at left (x~160 pipe px -> src_x=480 -> crop_x=176)
            if idx < 2:
                boxes = _FakeBoxes(
                    xyxy=[[70.0, 80.0, 130.0, 280.0]],
                    confs=[0.95],
                    clss=[0],
                    ids=[99],
                )
            elif idx < 40:
                boxes = _FakeBoxes(
                    xyxy=[[470.0, 80.0, 530.0, 280.0]],
                    confs=[0.9],
                    clss=[0],
                    ids=[7],
                )
            else:
                boxes = _FakeBoxes(
                    xyxy=[[130.0, 80.0, 190.0, 280.0]],
                    confs=[0.9],
                    clss=[0],
                    ids=[12],
                )
            return [_FakeResult(boxes)]

    orig_popen = reframe_mod.subprocess.Popen

    def _fake_popen(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "ffmpeg":
            return _FakeProc()
        return orig_popen(cmd, *args, **kwargs)

    monkeypatch.setattr(reframe_mod, "detect_torch_device", lambda: "cpu")
    monkeypatch.setattr(reframe_mod.subprocess, "Popen", _fake_popen)

    sendcmd_path = tmp_path / "track.sendcmd"
    fake_model = _FakeModel()
    plan_track_sendcmd(
        video_path=tmp_path / "fake.mp4",
        start=0.0,
        duration=duration,
        src_w=src_w,
        src_h=src_h,
        scenes=[0.15, 4.0, 9.85],
        model_path=tmp_path / "yolo.pt",
        sendcmd_path=sendcmd_path,
        sample_fps=sample_fps,
        output_fps=20,
        exclude_boxes=[],
        model=fake_model,
        logo_protect=False,
    )

    # ByteTrack reset ONLY occurred at the real mid-clip cut (frame 40 = 4.0s), NOT at 0.15s (frame 2) or 9.85s (frame 98)
    assert reset_frames == [40]

    # Parse emitted keyframes from sendcmd
    kfs: list[tuple[float, float]] = []
    for line in sendcmd_path.read_text(encoding="utf-8").splitlines():
        parts = line.rstrip(";").split()
        if len(parts) == 4 and parts[2] == "x":
            kfs.append((float(parts[0]), float(parts[3])))

    assert len(kfs) >= 2
    # Opening starts cleanly on Scene 1 subject (cx_src=1500, target_w=608 -> x=1196)
    assert kfs[0][0] == pytest.approx(0.0)
    assert kfs[0][1] == pytest.approx(1196.0, abs=1.0)
    # No spurious keyframe snap around t=0.15s or t=9.85s
    assert not any(0.05 <= t <= 0.35 for t, _ in kfs)
    assert not any(9.65 <= t <= 9.95 for t, _ in kfs)
    # Real mid-clip cut at t=4.0s snaps instantaneously to Scene 2 subject (cx_src=480, target_w=608 -> x=176)
    cut_kfs = [x for t, x in kfs if abs(t - 4.0) < 1e-4]
    assert len(cut_kfs) == 1
    assert cut_kfs[0] == pytest.approx(176.0, abs=1.0)
