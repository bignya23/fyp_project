# Complete Architecture and I/O Contract

## 1. End-to-End Workflow

```text
Node ID (0–255)
    ↓
packet_encoder.py: build 20-bit packet
    ↓
RollingShutterSimulator: render 1920×1080 BGR frame
    ↓
PNG frame (single image, live IPC, or benchmark in memory)
    ↓
OCCDemodulator.demodulate(frame)
    ├─ Stage 1: extract RoI and estimate distance
    ├─ Stage 2: produce 1D row waveform
    ├─ Stage 3: detrend and binarize
    └─ Stage 4: synchronize, decode, and validate CRC
    ↓
DemodResult (status, node ID, packet, CRC, signals, metrics)
    ↓
HUD, batch evaluator, or benchmark evaluator
```

## 2. Shared Protocol

Configuration source: `shared/protocol.json`.

| Field | Width | Layout | Value |
|---|---:|---:|---|
| Preamble | 8 bits | offsets 0–7 | `10101010` |
| Node ID | 8 bits | offsets 8–15 | integer `0–255` |
| CRC-4 | 4 bits | offsets 16–19 | CRC-4-ITU over preamble + node ID |

Full packet:

```text
[Preamble 8] [Node ID 8] [CRC-4 4] = 20 bits
```

Optical contract:

- LED modulation frequency: 2500 Hz
- Row readout time: 25 µs
- Nominal projected/striping relationship: 8 rows per bit in the protocol, with 16 rows per bit used in the README as a separate nominal derivation
- Frame: 1920×1080, BGR or grayscale, 8-bit
- OOK high state: 1.0
- OOK low state: 0.1
- Pinhole diameter: 0.25 m
- Focal length: 1200 px

## 3. Component I/O Table

| Component | Input | Processing | Output |
|---|---|---|---|
| `packet_encoder.build_packet()` | Node ID integer | encode preamble and CRC | 20-character packet string |
| `packet_encoder.verify_packet()` | 20-character packet string | verify preamble and recompute CRC | `bool` |
| `RollingShutterSimulator.render()` | node ID, distance, noise, phase, mode, optional seed | model projection, OOK, spatial profile, clutter, noise | `1920×1080` NumPy `uint8` BGR frame |
| `extract_roi()` | BGR or grayscale frame | threshold, morphology, contours | `(bbox, roi_crop, estimated_distance)` |
| `extract_waveform()` | cropped RoI array | central-width horizontal average; Gaussian smoothing | float 1D row profile |
| `baseline_and_binarize()` | 1D profile; polynomial/EVA settings | fit baseline, detrend, threshold | baseline, detrended signal, threshold, binary array |
| `decode_packet()` | frame, 1D signals, binary stream, distance, RoI | run-length/stripe estimate, sync, payload/CRC recovery | status and decoded fields |
| `OCCDemodulator.demodulate()` | BGR or grayscale frame | execute all four stages | `DemodResult` |
| Live receiver runner | PNG IPC updates | read and demodulate newest frame | OpenCV 4-quadrant HUD + terminal telemetry |
| Batch evaluator | ground-truth manifest and PNG files | compare each result with manifest | pass/fail table and optional pipeline figure |
| Benchmark runner | random seeds, distances, noise levels | run synthetic sweeps | JSON and CSV metrics |

## 4. Detailed Stage Contracts

### Stage 1: RoI Extraction

**Input**

- NumPy BGR or grayscale frame
- Default threshold sequence: 40, 30, 25, 20
- 1920×1080 assumptions for frame-center candidate selection

**Output**

- `roi_bbox`: `(x, y, w, h)` or `None`
- `roi_crop`: active grayscale crop, or `None`
- `estimated_dist_m`: `0.25 × 1200 / RoI_height`

The stage discards the outer 20% from the left and right of the detected box to reduce circular aperture edge effects.

### Stage 2: Waveform Extraction

**Input**

- Cropped RoI NumPy array
- `middle_frac=0.60`

**Processing**

- Convert BGR to grayscale if needed
- Average the center 60% across columns
- Produce one intensity value per row
- Apply a 1×3 Gaussian blur

**Output**

- Float32 1D signal of length equal to RoI height

### Stage 3: Baseline and Binarization

**Input**

- Raw 1D profile
- `poly_degree=2`
- `eva_window=20`
- `enable_detrending=True`

**Normal processing**

- Fit polynomial baseline
- Subtract baseline
- Calculate local minimum and maximum in a sliding window
- Threshold equals `(local_max + local_min) / 2`
- Binary value is `1` when detrended signal is above threshold

**Ablation processing**

- Compute raw signal mean
- Subtract mean
- Apply zero threshold
- No polynomial/EVA baseline correction

**Output**

- Baseline curve
- Detrended signal
- Threshold curve
- Int8 binary array

### Stage 4: Decode

**Input**

- Binarized row stream
- Estimated distance and RoI metadata

**Processing**

- Estimate symbol/stripe width from run lengths
- Search for alternating `10101010`
- Recover 20 bits cyclically from the synchronized offset
- Extract node ID and received CRC
- Recompute CRC-4

**Status values**

- `LOCKED`: node ID and CRC valid
- `CRC_ERROR`: synchronized packet but CRC mismatch
- `REJECTED (NO PREAMBLE)`: no valid synchronization pattern
- `NO_ROI`: no usable transmitter region or empty frame

## 5. `DemodResult` Contract

`receiver_demod/demodulator.py` returns:

| Field | Type | Meaning |
|---|---|---|
| `roi_bbox` | tuple or `None` | `(x, y, w, h)` in input-frame coordinates |
| `raw_1d_signal` | float array | Row-averaged RoI profile |
| `baseline_curve` | float array | Fitted beam baseline |
| `detrended_signal` | float array | Baseline-corrected profile |
| `threshold_curve` | float array | EVA threshold |
| `binary_stream` | string | Decoded 1/0 sequence |
| `status` | string | Lock/rejection/error state |
| `node_id` | int or `None` | Decoded 8-bit node |
| `node_id_bits` | string | 8-bit node representation |
| `crc_bits` | string | Received CRC-4 |
| `crc_valid` | bool | Recomputed CRC result |
| `latency_ms` | float | Stage 1–4 processing time |
| `preamble_offset` | int | Preamble position in binary stream |
| `stripe_width_px` | float | Estimated pixels per bit |
| `estimated_dist_m` | float | Pinhole distance estimate |
| `packet_bits` | string | Recovered 20-bit packet |

## 6. IPC and Data-Flow Boundaries

- Live transmitter writes `shared/live_stream/latest_frame.png`.
- Live receiver watches modification time and reads the frame with retry logic.
- Atomic write uses a temporary PNG followed by `os.replace()`.
- Sample-frame data uses `shared/sample_frames/ground_truth.json`.
- Benchmark JSON is written to `benchmarks/results.json`.
- Distance CSV is written to `benchmarks/data/ber_results.csv`.
- Presentation assets are written to `docs/assets/`.

## 7. Benchmark I/O

### Sweep A: distance

- Input: 2–20 m in 2 m steps, 50 frames per point, noise 10, target node 105
- Output: LED diameter, PRR, BER, latency, successful packet count, status
- Successful packet: `LOCKED`, correct node ID, and CRC pass

### Sweep B: detrending ablation

- Input: noise sigma 0–45, 50 frames per sigma, 8 m, node 105
- Output: accuracy with detrending, accuracy without detrending, gain

### Sweep C: false positives

- Input: 100 synthetic unmodulated frames, random 2–20 m, noise 5–30
- Output: rejected frame count, false locks, rejection rate, latency

## 8. Execution Entry Points

| Task | Command |
|---|---|
| Encode self-test | `python3 transmitter_sim/packet_encoder.py` |
| Live transmitter | `python3 transmitter_sim/run_sim.py` |
| Export samples | `python3 transmitter_sim/export_dataset.py` |
| Live receiver | `python3 receiver_demod/run_receiver.py --mode live` |
| Single-frame receiver | `python3 receiver_demod/run_receiver.py --mode image --path <png>` |
| Batch sample verification | `python3 receiver_demod/batch_eval.py` |
| Distance sweep | `python3 benchmarks/eval_ber_vs_distance.py` |
| Full benchmark suite | `python3 benchmarks/run_benchmarks.py` |
| Generate plots | `python3 benchmarks/plot_results.py` |
