"""
run_city_sim.py — Interactive & Headless Smart-City Driving OCC Simulator
@sim-agent | FYP_Project/transmitter_sim/

Simulates a car moving through a smart-city corridor with multiple overhead
modulated OCC streetlights and multiple oncoming unmodulated car headlights.

Streams clean 1920x1080 frames atomically to:
    shared/live_stream/latest_frame.png
for real-time demodulation by receiver_demod/run_receiver.py --mode live.

Usage:
    # Interactive live window (paired with run_receiver.py --mode live)
    python3 transmitter_sim/run_city_sim.py

    # Headless video export
    python3 transmitter_sim/run_city_sim.py --headless --duration 8 --export-video docs/assets/smart_city_demo.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from transmitter_sim.channel_model import FRAME_H, FRAME_W
from transmitter_sim.city_scene import CityFrameMetadata, SmartCitySimulator
from transmitter_sim.topview_renderer import render_topview

LIVE_STREAM_DIR = _REPO_ROOT / "shared" / "live_stream"
LATEST_FRAME_PATH = LIVE_STREAM_DIR / "latest_frame.png"
CITY_STATE_PATH = LIVE_STREAM_DIR / "city_state.json"
RX_STATUS_PATH = LIVE_STREAM_DIR / "rx_status.json"
WINDOW_NAME = "Smart-City Moving Car OCC Simulator"
TOPVIEW_WINDOW_NAME = "OCC Smart-City Top View (3D Bird's-Eye)"
DISPLAY_SCALE = 0.5


def _atomic_write_png(path: Path, frame: np.ndarray) -> None:
    """Atomically write PNG via temp file + os.replace to avoid mid-read corruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp.png")
    cv2.imwrite(str(tmp_path), frame)
    os.replace(str(tmp_path), str(path))


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Atomically write JSON state snapshot via temp file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp.json")
    tmp_path.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(str(tmp_path), str(path))


def _read_rx_status() -> Optional[Dict[str, Any]]:
    if not RX_STATUS_PATH.exists():
        return None
    try:
        txt = RX_STATUS_PATH.read_text(encoding="utf-8")
        return json.loads(txt) if txt.strip() else None
    except Exception:
        return None


def draw_city_overlay(
    frame: np.ndarray,
    meta: CityFrameMetadata,
    noise_level: float,
    fps: float,
    draw_boxes: bool = True,
) -> np.ndarray:
    """Render telemetry and optional light labels onto a display copy of the frame."""
    vis = frame.copy()

    if draw_boxes:
        for light in meta.lights:
            r = int(np.ceil(light.led_px_diameter / 2.0))
            x0 = max(0, light.cx - r)
            y0 = max(0, light.cy - r)
            x1 = min(FRAME_W - 1, light.cx + r)
            y1 = min(FRAME_H - 1, light.cy + r)
            if light.kind == "occ_streetlight":
                color = (60, 220, 60)
                label = f"OCC ID:{light.node_id} ({light.distance_m:.1f}m, {light.led_px_diameter:.0f}px)"
            elif light.kind == "headlight":
                color = (0, 195, 255)
                label = f"HEADLIGHT ({light.distance_m:.1f}m)"
            else:
                color = (60, 60, 220)
                label = f"TAILLIGHT ({light.distance_m:.1f}m)"

            cv2.rectangle(vis, (x0, y0), (x1, y1), color, 2)
            cv2.putText(
                vis,
                label,
                (x0, max(y0 - 8, 20)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                color,
                1,
                cv2.LINE_AA,
            )

    nearest = meta.nearest_occ
    nearest_str = (
        f"Node {nearest.node_id} @ {nearest.distance_m:.1f}m ({nearest.led_px_diameter:.0f}px)"
        if nearest
        else "None in FOV"
    )
    lines = [
        f"SMART-CITY OCC DRIVING SIM | t={meta.sim_time_s:5.1f}s",
        f"Ego Distance : {meta.ego_z_m:6.1f} m   Speed: {meta.ego_speed_mps:4.1f} m/s",
        f"Nearest TX   : {nearest_str}",
        f"Active OCC   : {meta.active_occ_nodes}",
        f"Headlights   : {meta.headlight_count} oncoming   Noise sigma: {noise_level:.0f}",
        f"Stream FPS   : {fps:4.1f}",
    ]

    overlay = vis.copy()
    cv2.rectangle(overlay, (10, 10), (510, 24 + len(lines) * 24), (15, 15, 18), cv2.FILLED)
    cv2.addWeighted(overlay, 0.72, vis, 0.28, 0, vis)

    for idx, text in enumerate(lines):
        col = (120, 240, 160) if idx == 0 else (225, 235, 240)
        cv2.putText(
            vis,
            text,
            (22, 34 + idx * 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            col,
            1,
            cv2.LINE_AA,
        )
    return vis


def _parse_node_ids(raw: str) -> List[int]:
    ids = [int(tok.strip()) for tok in raw.split(",") if tok.strip()]
    if not ids:
        raise ValueError("Provide at least one node ID.")
    for nid in ids:
        if not (0 <= nid <= 255):
            raise ValueError(f"Node ID out of range [0, 255]: {nid}")
    return ids


def run_simulation(args: argparse.Namespace) -> None:
    node_cycle = _parse_node_ids(args.node_ids)
    sim = SmartCitySimulator(
        node_cycle=node_cycle,
        ego_speed_mps=args.speed,
        num_oncoming_cars=args.oncoming,
        seed=args.seed,
    )

    writer: Optional[cv2.VideoWriter] = None
    if args.export_video is not None:
        out_path = args.export_video if args.export_video.is_absolute() else (_REPO_ROOT / args.export_video)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(out_path), fourcc, float(args.fps), (FRAME_W, FRAME_H))
        if not writer.isOpened():
            raise RuntimeError(f"Failed to open VideoWriter for {out_path}")
        print(f"[run_city_sim] Exporting video → {out_path} ({args.fps:.1f} FPS)")

    if not args.headless:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
        disp_w = int(FRAME_W * DISPLAY_SCALE)
        disp_h = int(FRAME_H * DISPLAY_SCALE)
        cv2.resizeWindow(WINDOW_NAME, disp_w, disp_h)
        _noop = lambda _v: None
        cv2.createTrackbar("Speed (m/s)", WINDOW_NAME, int(round(args.speed)), 25, _noop)
        cv2.createTrackbar("Noise (sigma)", WINDOW_NAME, int(round(args.noise)), 35, _noop)
        cv2.createTrackbar("Oncoming Cars", WINDOW_NAME, int(args.oncoming), 4, _noop)
        cv2.createTrackbar("Pause (0/1)", WINDOW_NAME, 0, 1, _noop)
        if args.with_topview:
            cv2.namedWindow(TOPVIEW_WINDOW_NAME, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(TOPVIEW_WINDOW_NAME, 760, 860)
        print(f"[run_city_sim] Interactive window opened ({disp_w}x{disp_h}). Press Space to pause, Q/Esc to quit.")
    else:
        print(f"[run_city_sim] Headless mode: duration={args.duration}s @ {args.fps} FPS")

    if not args.no_ipc:
        print(f"[run_city_sim] Streaming IPC frames → {LATEST_FRAME_PATH}")
        print(f"[run_city_sim] Streaming 3D world state → {CITY_STATE_PATH}")

    dt_step = 1.0 / max(args.fps, 1.0)
    total_steps = int(round(args.duration * args.fps)) if args.duration is not None else None
    step_idx = 0
    noise_level = float(args.noise)
    last_t = time.perf_counter()
    smooth_fps = float(args.fps)

    try:
        while True:
            if total_steps is not None and step_idx >= total_steps:
                break

            paused = False
            if not args.headless:
                sim.ego_speed_mps = float(cv2.getTrackbarPos("Speed (m/s)", WINDOW_NAME))
                noise_level = float(cv2.getTrackbarPos("Noise (sigma)", WINDOW_NAME))
                sim.set_num_oncoming_cars(cv2.getTrackbarPos("Oncoming Cars", WINDOW_NAME))
                paused = cv2.getTrackbarPos("Pause (0/1)", WINDOW_NAME) == 1

            if not paused:
                sim.step(dt_step)

            t0 = time.perf_counter()
            raw_frame, meta = sim.render(noise_level=noise_level)
            world_state = sim.get_world_state()

            if not args.no_ipc:
                _atomic_write_png(LATEST_FRAME_PATH, raw_frame)
                _atomic_write_json(CITY_STATE_PATH, world_state)

            elapsed = max(time.perf_counter() - last_t, 1e-4)
            last_t = time.perf_counter()
            inst_fps = 1.0 / elapsed
            smooth_fps = 0.8 * smooth_fps + 0.2 * inst_fps

            vis = draw_city_overlay(raw_frame, meta, noise_level, smooth_fps, draw_boxes=args.show_boxes)

            if writer is not None:
                writer.write(vis)

            if not args.headless:
                small = cv2.resize(vis, (int(FRAME_W * DISPLAY_SCALE), int(FRAME_H * DISPLAY_SCALE)), interpolation=cv2.INTER_AREA)
                cv2.imshow(WINDOW_NAME, small)
                if args.with_topview:
                    top_img = render_topview(world_state, rx_status=_read_rx_status())
                    cv2.imshow(TOPVIEW_WINDOW_NAME, top_img)
                wait_ms = max(1, int(dt_step * 1000) - int((time.perf_counter() - t0) * 1000))
                key = cv2.waitKey(wait_ms) & 0xFF
                if key in (ord("q"), ord("Q"), 27):
                    break
                if key == ord(" "):
                    curr = cv2.getTrackbarPos("Pause (0/1)", WINDOW_NAME)
                    cv2.setTrackbarPos("Pause (0/1)", WINDOW_NAME, 0 if curr else 1)

            step_idx += 1
    finally:
        if writer is not None:
            writer.release()
        if not args.headless:
            cv2.destroyAllWindows()

    print(f"[run_city_sim] Finished {step_idx} frames (ego_z={sim.ego_z_m:.1f}m).")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Smart-City Moving Car & Multi-Headlight OCC Simulator")
    parser.add_argument("--speed", type=float, default=4.0, help="Initial ego car speed in m/s (default 4.0)")
    parser.add_argument("--noise", type=float, default=5.0, help="Readout noise sigma (default 5.0)")
    parser.add_argument("--oncoming", type=int, default=2, help="Number of oncoming headlight cars (default 2)")
    parser.add_argument("--node-ids", type=str, default="105,208,42,177", help="Comma-separated streetlight Node IDs")
    parser.add_argument("--fps", type=float, default=15.0, help="Simulation step rate in FPS (default 15.0)")
    parser.add_argument("--duration", type=float, default=None, help="Duration in seconds (defaults to 8.0s if --headless)")
    parser.add_argument("--headless", action="store_true", help="Run without OpenCV GUI window")
    parser.add_argument("--export-video", type=Path, default=None, help="Optional MP4 output path")
    parser.add_argument("--show-boxes", action="store_true", default=True, help="Draw ground-truth overlay boxes on preview/video")
    parser.add_argument("--no-boxes", dest="show_boxes", action="store_false", help="Hide boxes on preview/video")
    parser.add_argument("--no-ipc", action="store_true", help="Do not overwrite shared/live_stream/latest_frame.png")
    parser.add_argument("--with-topview", action="store_true", help="Also open the 3D Top-View window in this process")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()
    if args.headless and args.duration is None:
        args.duration = 8.0
    return args


if __name__ == "__main__":
    run_simulation(parse_args())
