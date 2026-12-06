#!/usr/bin/env python3
"""Generate one synthetic OCC rolling-shutter frame with specific parameters."""

import argparse
import sys
from pathlib import Path

import cv2

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from transmitter_sim.channel_model import RollingShutterSimulator


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a synthetic OCC frame with a specific configuration."
    )
    parser.add_argument("--node-id", type=int, default=100)
    parser.add_argument("--distance", "--distance-m", dest="distance_m", type=float, default=10.0)
    parser.add_argument("--noise", "--noise-level", dest="noise_level", type=float, default=5.0)
    parser.add_argument("--phase", "--phase-shift-px", dest="phase_shift_px", type=int, default=0)
    parser.add_argument("--unmodulated", action="store_true")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-clutter", action="store_true")
    parser.add_argument("--output", "-o", type=Path, default=Path(""))
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if not 0 <= args.node_id <= 255:
        raise SystemExit("--node-id must be between 0 and 255")

    sim = RollingShutterSimulator(add_clutter=not args.no_clutter)
    frame = sim.render(
        node_id=args.node_id,
        distance_m=args.distance_m,
        noise_level=args.noise_level,
        phase_shift_px=args.phase_shift_px,
        unmodulated_mode=args.unmodulated,
        seed=args.seed,
    )

    if args.output == Path(""):
        args.output = Path(f"output/frame_node{args.node_id}_dist{args.distance_m}m_noise{args.noise_level}_phase{args.phase_shift_px}px_seed{args.seed}.png")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(args.output), frame):
        raise SystemExit(f"Failed to write frame: {args.output}")

    print(
        f"Saved {args.output} | node_id={args.node_id} | distance={args.distance_m}m "
        f"| noise={args.noise_level} | phase={args.phase_shift_px}px "
        f"| mode={'unmodulated' if args.unmodulated else 'OCC'} | seed={args.seed}"
    )


if __name__ == "__main__":
    main()
