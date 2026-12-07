"""
eval_ber_vs_distance.py — Distance Sweep & BER Evaluator
@benchmark-agent | FYP_Project/benchmarks/

Executes synthetic sweeps across distances [2, 3, 5, 6, 8] m and noise levels,
and exports metrics to benchmarks/data/ber_results.csv.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from transmitter_sim.channel_model import RollingShutterSimulator
from receiver_demod.demodulator import OCCDemodulator
from benchmarks.run_benchmarks import (
    DEFAULT_DISTANCES,
    DEFAULT_SWEEP_A_NOISES,
    run_sweep_a,
    save_csv,
    BER_CSV_PATH,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate BER and PRR vs. Distance")
    parser.add_argument("--frames-per-point", type=int, default=15, help="Frames per (distance, noise) cell (default 15)")
    parser.add_argument(
        "--noise-levels",
        type=float,
        nargs="+",
        default=DEFAULT_SWEEP_A_NOISES,
        help="Readout noise sigmas to sweep at each distance (default: 5 10 20 30)",
    )
    args = parser.parse_args()

    sim = RollingShutterSimulator(add_clutter=True)
    demod = OCCDemodulator()
    distances = list(DEFAULT_DISTANCES)

    sweep_a = run_sweep_a(
        sim,
        demod,
        distances,
        frames_per_point=args.frames_per_point,
        noise_levels=args.noise_levels,
    )
    save_csv(sweep_a, BER_CSV_PATH)


if __name__ == "__main__":
    main()
