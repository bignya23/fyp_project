# Implemented Till Now

**Repository:** Rolling Shutter Optical Camera Communication (OCC) Localization Framework  
**Protocol:** v1.1  
**Status:** Phase 2 implementation complete; integration/test infrastructure remains pending.

## 1. System Goal

The implemented system demonstrates a synthetic-to-receiver OCC pipeline for infrastructure localization. A modulated light encodes an 8-bit node ID; a rolling-shutter camera represents the modulation as horizontal stripes; the receiver locates the light, extracts a waveform, binarizes it, synchronizes with a preamble, and validates a CRC.

## 2. Implemented Features

### 2.1 Packet and Protocol

- 20-bit packet: `Preamble[8] + Node_ID[8] + CRC_4[4]`
- Preamble: `10101010` / `0xAA`
- Node ID range: `0–255`
- CRC-4-ITU: polynomial `0x13`, initial remainder `0`, final XOR `0`
- CRC and node-ID encoding exposed through `transmitter_sim/packet_encoder.py`
- Shared configuration stored in `shared/protocol.json`

### 2.2 Synthetic Optical Channel

- 1920×1080 BGR frame generation
- Pinhole distance-to-aperture projection
- 2D Gaussian beam/profile
- Rolling-shutter row-to-time modulation
- OOK high/low states
- Gaussian sensor noise
- Urban background and clutter blobs
- Phase-offset support for asynchronous frame starts
- Unmodulated headlight mode for false-positive testing

### 2.3 Four-Stage Receiver

1. **RoI extraction:** grayscale conversion, thresholding, morphology, contours, central candidate selection, distance estimate.
2. **Waveform extraction:** averaging the middle 60% of the RoI by row, followed by light 1D smoothing.
3. **Binarization:** polynomial baseline detrending and EVA local extreme averaging, or raw thresholding in ablation mode.
4. **Decoding:** stripe-width estimation, preamble search, cyclic 20-bit packet sampling, node-ID extraction, and CRC verification.

The receiver returns a structured `DemodResult`, including status, node ID, CRC validity, packet bits, RoI, 1D signals, distance estimate, stripe width, preamble offset, and latency.

### 2.4 Interactive Demonstration

- Transmitter GUI with Node ID, distance, noise, phase shift, and headlight trackbars
- Live 1920×1080 frame rendering
- Atomic file-based IPC output at `shared/live_stream/latest_frame.png`
- Receiver GUI in live or single-image mode
- 4-quadrant HUD for frame/RoI, waveform, and telemetry

### 2.5 Dataset and Ground Truth

`transmitter_sim/export_dataset.py` defines a 9-frame dataset: Node 105 and 208 samples at 3 m, 10 m, and 18 m, one noisy frame, one phase-shifted frame, and one unmodulated headlight frame. The manifest is `shared/sample_frames/ground_truth.json`.

### 2.6 Benchmarking

- Distance sweep across 2–20 m
- PRR and BER calculation
- Processing latency measurement
- Baseline-detrending ablation sweep
- Unmodulated-headlight false-lock sweep
- JSON and presentation outputs

## 3. Verified Metrics Recorded

The recorded values in `benchmarks/results.json` are:

| Metric | Recorded Result |
|---|---:|
| Mean end-to-end latency | 5.579872 ms |
| FPS equivalent | 179.2 FPS |
| False-positive rejection | 100%; 0 false locks across 100 frames |
| Maximum point labeled RELIABLE | 8 m: 90% PRR, BER 0.1000 |
| Maximum detrending gain | +58% at noise sigma 5 |

The older/other project status files report slightly different mean latency values (for example 5.95 ms). Treat `benchmarks/results.json` as the latest structured benchmark artifact unless the benchmarks are rerun.

## 4. Command-Level Outputs

- `python3 transmitter_sim/export_dataset.py`
  - PNG samples under `shared/sample_frames/`
  - `shared/sample_frames/ground_truth.json`
  - `docs/assets/sim_distance_comparison.png`
- `python3 receiver_demod/batch_eval.py --no-fig`
  - terminal pass/fail table
  - optional `docs/assets/demod_pipeline_4stage.png`
- `python3 benchmarks/run_benchmarks.py`
  - `benchmarks/results.json`
  - `benchmarks/data/ber_results.csv`
- `python3 benchmarks/plot_results.py`
  - publication plots under `docs/assets/`
  - mirror plot under `benchmarks/plots/`
  - `docs/assets/summary_metrics.md`

## 5. What Is Not Yet Implemented

These items remain explicitly pending in `TASKS.md`:

- End-to-end smoke test in a pytest harness
- Shared `conftest.py` fixtures and unit-test directories
- Formal JSON Schema validation in `shared/schemas/`
- Protocol validation tests shared by transmitter and receiver

Additional repository observations:

- `receiver_demod/CMakeLists.txt` is a C++ build placeholder only; active implementation is Python/OpenCV.
- `shared/schemas/` and `shared/samples/` are placeholders.
- Generated PNG and CSV artifacts are not all currently present and should be recreated with their scripts.
- `AGENTS.md` establishes ownership, but the remaining coordination work is not an application feature.

## 6. Recreate the Implemented Pipeline

```bash
pip install -r requirements.txt

# Generate synthetic frames
python3 transmitter_sim/export_dataset.py

# Validate the sample dataset
python3 receiver_demod/batch_eval.py

# Run benchmarks
python3 benchmarks/run_benchmarks.py
python3 benchmarks/plot_results.py

# Optional live demo (two terminals)
python3 transmitter_sim/run_sim.py
python3 receiver_demod/run_receiver.py --mode live
