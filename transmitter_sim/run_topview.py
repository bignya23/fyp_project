"""
run_topview.py — Screen 3: Live 3D Top-View Smart-City Map
@sim-agent | FYP_Project/transmitter_sim/

Watches the atomic IPC world-state file written by run_city_sim.py:
    shared/live_stream/city_state.json
and optionally the receiver lock status:
    shared/live_stream/rx_status.json

Displays a live 3D bird's-eye top-down view of the ego vehicle, oncoming
headlight cars, and overhead OCC streetlights in a dedicated 3rd window.

Usage:
    # Live Screen 3 (run alongside run_city_sim.py and run_receiver.py --mode live)
    python3 transmitter_sim/run_topview.py

    # Headless snapshot / standalone demo MP4 export
    python3 transmitter_sim/run_topview.py --standalone --headless --duration 6 --export-video docs/assets/smart_city_topview_demo.mp4
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from transmitter_sim.city_scene import SmartCitySimulator
from transmitter_sim.topview_renderer import render_topview

LIVE_STREAM_DIR = _REPO_ROOT / "shared" / "live_stream"
CITY_STATE_PATH = LIVE_STREAM_DIR / "city_state.json"
RX_STATUS_PATH = LIVE_STREAM_DIR / "rx_status.json"
WINDOW_NAME = "OCC Smart-City Top View (3D Bird's-Eye)"


def _read_json_atomic(path: Path, retries: int = 4) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    for _ in range(retries):
        try:
            text = path.read_text(encoding="utf-8")
            if text.strip():
                return json.loads(text)
        except Exception:
            time.sleep(0.01)
    return None


def run_live_ipc(width: int, height: int) -> None:
    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(WINDOW_NAME, width, height)

    placeholder = np.full((height, width, 3), (20, 22, 26), dtype=np.uint8)
    cv2.putText(
        placeholder,
        "Waiting for Smart-City Simulator (city_state.json)...",
        (60, height // 2),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (190, 205, 220),
        1,
        cv2.LINE_AA,
    )
    cv2.imshow(WINDOW_NAME, placeholder)

    print(f"[run_topview] Screen 3 LIVE mode started. Watching {CITY_STATE_PATH}")
    print("[run_topview] Press Q or Esc to quit.")

    last_mtime = -1.0
    try:
        while True:
            key = cv2.waitKey(25) & 0xFF
            if key in (ord("q"), ord("Q"), 27):
                break

            if not CITY_STATE_PATH.exists():
                continue

            try:
                mtime = os.path.getmtime(CITY_STATE_PATH)
            except OSError:
                continue

            if mtime <= last_mtime:
                continue

            state = _read_json_atomic(CITY_STATE_PATH)
            if state is None:
                continue

            last_mtime = mtime
            rx_status = _read_json_atomic(RX_STATUS_PATH, retries=1)
            img = render_topview(state, rx_status=rx_status, width=width, height=height)
            cv2.imshow(WINDOW_NAME, img)
    finally:
        cv2.destroyAllWindows()
        print("[run_topview] Exited cleanly.")


def run_standalone(args: argparse.Namespace) -> None:
    sim = SmartCitySimulator(
        ego_speed_mps=args.speed,
        num_oncoming_cars=args.oncoming,
        seed=args.seed,
    )

    writer: Optional[cv2.VideoWriter] = None
    if args.export_video is not None:
        out_path = args.export_video if args.export_video.is_absolute() else (_REPO_ROOT / args.export_video)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        writer = cv2.VideoWriter(
            str(out_path),
            cv2.VideoWriter_fourcc(*"mp4v"),
            float(args.fps),
            (args.width, args.height),
        )
        print(f"[run_topview] Exporting Top-View video → {out_path}")

    if not args.headless:
        cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(WINDOW_NAME, args.width, args.height)

    dt_step = 1.0 / max(args.fps, 1.0)
    steps = int(round(args.duration * args.fps)) if args.duration is not None else None
    idx = 0

    try:
        while steps is None or idx < steps:
            sim.step(dt_step)
            state = sim.get_world_state()
            img = render_topview(state, rx_status=None, width=args.width, height=args.height)

            if writer is not None:
                writer.write(img)

            if idx == 18 and args.save is not None:
                save_path = args.save if args.save.is_absolute() else (_REPO_ROOT / args.save)
                save_path.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(save_path), img)
                print(f"[run_topview] Saved preview PNG → {save_path}")

            if not args.headless:
                cv2.imshow(WINDOW_NAME, img)
                if (cv2.waitKey(max(1, int(dt_step * 1000))) & 0xFF) in (ord("q"), ord("Q"), 27):
                    break

            idx += 1
    finally:
        if writer is not None:
            writer.release()
        if not args.headless:
            cv2.destroyAllWindows()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Screen 3: 3D Bird's-Eye Top-View Smart-City Display")
    parser.add_argument("--standalone", action="store_true", help="Run standalone internal simulation instead of IPC")
    parser.add_argument("--headless", action="store_true", help="Skip OpenCV GUI window")
    parser.add_argument("--width", type=int, default=760, help="Window width (default 760)")
    parser.add_argument("--height", type=int, default=860, help="Window height (default 860)")
    parser.add_argument("--speed", type=float, default=4.0, help="Standalone car speed in m/s")
    parser.add_argument("--oncoming", type=int, default=3, help="Standalone oncoming cars")
    parser.add_argument("--fps", type=float, default=15.0, help="Standalone FPS")
    parser.add_argument("--duration", type=float, default=None, help="Standalone duration in seconds")
    parser.add_argument("--save", type=Path, default=None, help="Optional snapshot PNG output path")
    parser.add_argument("--export-video", type=Path, default=None, help="Optional MP4 video output path")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()
    if args.standalone and args.headless and args.duration is None:
        args.duration = 6.0
    return args


def main() -> None:
    args = parse_args()
    if args.standalone:
        run_standalone(args)
    else:
        run_live_ipc(width=args.width, height=args.height)


if __name__ == "__main__":
    main()
