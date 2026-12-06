#!/usr/bin/env python3
"""Run OCC demodulation stages on an image and save all intermediates."""

import argparse
import json
import sys
from pathlib import Path

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from receiver_demod.demodulator import OCCDemodulator


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run all OCC demodulation stages and save intermediate images and data."
    )
    parser.add_argument("image", type=Path, help="Input frame image")
    parser.add_argument("--output-root", type=Path, default=REPO_ROOT / "output" / "demodulation")
    parser.add_argument("--roi-threshold", type=int, default=40)
    parser.add_argument("--poly-degree", type=int, default=2)
    parser.add_argument("--eva-window", type=int, default=20)
    parser.add_argument("--no-detrending", action="store_true")
    return parser.parse_args()


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def draw_roi(frame: np.ndarray, bbox: tuple[int, int, int, int] | None) -> np.ndarray:
    out = frame.copy()
    if bbox is not None:
        x, y, w, h = bbox
        cv2.rectangle(out, (x, y), (x + w, y + h), (0, 255, 0), 3)
        cv2.putText(out, "Detected OCC transmitter", (x, max(y - 12, 25)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2, cv2.LINE_AA)
    return out


def save_waveform_graph(path: Path, raw: np.ndarray, title: str) -> None:
    fig, ax = plt.subplots(figsize=(12, 5), dpi=160)
    ax.plot(raw, linewidth=1.2)
    ax.set_title(title)
    ax.set_xlabel("RoI row index")
    ax.set_ylabel("Mean intensity")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def save_processing_graphs(
    path: Path,
    raw: np.ndarray,
    baseline: np.ndarray,
    detrended: np.ndarray,
    threshold: np.ndarray,
    binary: np.ndarray,
) -> None:
    x = np.arange(len(raw))
    fig, axes = plt.subplots(3, 1, figsize=(12, 9), dpi=160, sharex=True)

    axes[0].plot(x, raw, color="#2f81f7", label="Stage 2: Raw waveform")
    if len(baseline):
        axes[0].plot(x, baseline, color="#f0883e", label="Polynomial baseline", linewidth=1.5)
    axes[0].set_ylabel("Intensity")
    axes[0].legend(loc="upper right")
    axes[0].grid(True, alpha=0.3)

    axes[1].plot(x, detrended, color="#3fb950", label="Detrended waveform")
    if len(threshold):
        axes[1].plot(x, threshold, color="#f85149", label="EVA threshold", linewidth=1.2)
    axes[1].axhline(0, color="gray", linewidth=0.8)
    axes[1].set_ylabel("Amplitude")
    axes[1].legend(loc="upper right")
    axes[1].grid(True, alpha=0.3)

    axes[2].step(x, binary, where="mid", color="#d2a8ff", linewidth=1.0)
    axes[2].set_xlabel("RoI row index")
    axes[2].set_ylabel("Binary")
    axes[2].set_yticks([0, 1])
    axes[2].grid(True, alpha=0.3)

    fig.suptitle("Stage 2–3: Waveform, Detrending and Binarization")
    fig.tight_layout(rect=[0, 0, 1, 0.97])
    fig.savefig(path)
    plt.close(fig)


def run_length_segments(binary: np.ndarray) -> list[dict]:
    if len(binary) == 0:
        return []

    segments = []
    start = 0
    value = int(binary[0])
    for i in range(1, len(binary)):
        current = int(binary[i])
        if current != value:
            segments.append({"start": start, "end": i - 1, "length": i - start, "value": value})
            start = i
            value = current
    segments.append({"start": start, "end": len(binary) - 1,
                     "length": len(binary) - start, "value": value})
    return segments


def main() -> None:
    args = parse_args()

    image_path = args.image.resolve()
    if not image_path.is_file():
        raise SystemExit(f"Input image does not exist: {image_path}")

    frame = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if frame is None:
        raise SystemExit(f"Could not read image: {image_path}")

    folder_name = image_path.stem
    run_dir = args.output_root.resolve() / folder_name
    run_dir.mkdir(parents=True, exist_ok=True)

    cv2.imwrite(str(run_dir / "00_original.png"), frame)

    # Stage 1–4 via OCCDemodulator (exact parity with run_receiver.py)
    result = OCCDemodulator(
        roi_threshold=args.roi_threshold,
        poly_degree=args.poly_degree,
        eva_window=args.eva_window,
        enable_detrending=not args.no_detrending,
    ).demodulate(frame)

    roi_bbox = result.roi_bbox
    estimated_distance = result.estimated_dist_m
    roi_frame = draw_roi(frame, roi_bbox)
    cv2.imwrite(str(run_dir / "01_after_stage1_roi.png"), roi_frame)

    roi_crop = None
    if roi_bbox is not None:
        x, y, w, h = roi_bbox
        shrink_x = max(int(w * 0.20), 1)
        xi = max(x + shrink_x, 0)
        wi = max(w - 2 * shrink_x, 4)
        xi = min(xi, frame.shape[1] - wi)
        roi_crop = frame[y : min(y + max(h, 4), frame.shape[0]), xi : xi + wi]
        cv2.putText(roi_frame, f"Distance: {estimated_distance:.2f} m", (20, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2, cv2.LINE_AA)
        cv2.imwrite(str(run_dir / "01_after_stage1_roi_telemetry.png"), roi_frame)
        cv2.imwrite(str(run_dir / "01_roi_crop.png"), roi_crop)

    if roi_bbox is None or roi_crop is None or roi_crop.size == 0:
        save_json(run_dir / "demodulation_result.json", {
            "input_image": str(image_path),
            "status": "NO_ROI",
            "node_id": None,
            "crc_valid": False,
        })
        print(f"No RoI found. Debug output saved to: {run_dir}")
        return

    # Stage 2: row waveform extraction
    raw = result.raw_1d_signal
    save_waveform_graph(run_dir / "02_after_stage2_raw_waveform.png",
                        raw, "Stage 2: 2D-to-1D Row Waveform")

    np.save(run_dir / "02_raw_waveform.npy", raw)

    # Stage 3: detrending and binarization
    baseline = result.baseline_curve
    detrended = result.detrended_signal
    threshold = result.threshold_curve
    binary = np.array([int(ch) for ch in result.binary_stream], dtype=np.int8)

    save_processing_graphs(
        run_dir / "03_after_stage3_detrending_binarization.png",
        raw, baseline, detrended, threshold, binary,
    )
    cv2.imwrite(str(run_dir / "03_binary_stream.png"),
                (binary.astype(np.uint8).reshape(-1, 1) * 255).repeat(40, axis=1))

    np.save(run_dir / "03_baseline.npy", baseline)
    np.save(run_dir / "03_detrended.npy", detrended)
    np.save(run_dir / "03_threshold.npy", threshold)
    np.save(run_dir / "03_binary.npy", binary)

    # Stage 4: stripe width, preamble synchronization and decoding
    status = result.status
    node_id = result.node_id
    node_id_bits = result.node_id_bits
    crc_bits = result.crc_bits
    crc_valid = result.crc_valid
    stripe_px = result.stripe_width_px
    preamble_offset = result.preamble_offset
    packet_bits = result.packet_bits

    decode_figure = run_dir / "04_after_stage4_decoded.png"
    fig, ax = plt.subplots(figsize=(12, 5), dpi=160)
    ax.step(np.arange(len(binary)), binary, where="mid", linewidth=1.0)
    if preamble_offset >= 0:
        ax.axvspan(preamble_offset, preamble_offset + 8 * max(stripe_px, 1),
                   color="#3fb950", alpha=0.18, label="Preamble region")
        ax.legend(loc="upper right")
    ax.set_title("Stage 4: Stripe Width, Preamble Synchronization and Packet Sampling")
    ax.set_xlabel("Binary stream index")
    ax.set_ylabel("Bit")
    ax.set_yticks([0, 1])
    ax.grid(True, alpha=0.3)

    summary = (
        f"Status: {status}\n"
        f"Node ID: {node_id if node_id is not None else 'N/A'}"
        f"{' (' + node_id_bits + ')' if node_id_bits else ''}\n"
        f"Packet: {packet_bits if packet_bits else 'N/A'}\n"
        f"CRC: {'PASS' if crc_valid else 'FAIL'} | {crc_bits or 'N/A'}\n"
        f"Stripe width: {stripe_px:.2f} px/bit\n"
        f"Preamble offset: {preamble_offset}\n"
        f"Estimated distance: {estimated_distance:.2f} m"
    )
    ax.text(0.02, 0.02, summary, transform=ax.transAxes, va="bottom", ha="left",
            fontsize=9, family="monospace", bbox=dict(boxstyle="round", facecolor="white", alpha=0.85))
    fig.tight_layout()
    fig.savefig(decode_figure)
    plt.close(fig)

    save_json(run_dir / "demodulation_result.json", {
        "input_image": str(image_path),
        "status": status,
        "node_id": node_id,
        "node_id_bits": node_id_bits,
        "received_crc_bits": crc_bits,
        "crc_valid": crc_valid,
        "packet_bits": packet_bits,
        "preamble_offset": preamble_offset,
        "stripe_width_px": stripe_px,
        "estimated_distance_m": estimated_distance,
        "roi_bbox": list(roi_bbox),
        "roi_size": {"width": int(roi_crop.shape[1]), "height": int(roi_crop.shape[0])},
        "latency_ms": result.latency_ms,
        "binary_stream": "".join(str(int(v)) for v in binary),
        "run_length_segments": run_length_segments(binary),
        "settings": {
            "poly_degree": args.poly_degree,
            "eva_window": args.eva_window,
            "detrending": not args.no_detrending,
        },
    })

    print(f"Input: {image_path}")
    print(f"Status: {status}")
    print(f"Node ID: {node_id}")
    print(f"CRC: {'PASS' if crc_valid else 'FAIL'}")
    print(f"Intermediate files saved to: {run_dir}")


if __name__ == "__main__":
    main()
