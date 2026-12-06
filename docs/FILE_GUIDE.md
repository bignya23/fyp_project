# Codebase File Guide

## Root Files

| Path | Responsibility | Input | Output |
|---|---|---|---|
| `README.md` | Project overview and quickstart | — | Human setup instructions |
| `ARCHITECTURE.md` | Original architecture, mathematics, and protocol contract | — | Technical specification |
| `PROJECT_STATUS.md` | Milestone, metrics, risks, and verification status | — | Status report |
| `TASKS.md` | Prioritized implementation backlog | — | Task state |
| `HANDOFF_LOG.md` | Chronological multi-agent handoff record | — | Development history |
| `AGENTS.md` | Ownership and collaboration boundaries | — | Agent rules |
| `requirements.txt` | Python dependency list | pip | Environment packages |
| `.gitignore` | Excludes generated caches, binaries, and temporary files | Git | Cleaner working tree |

## `.agents/`

| File | Responsibility |
|---|---|
| `coordinator-agent.md` | Coordinator role and contract-enforcement instructions |
| `sim-agent.md` | Synthetic generator ownership instructions |
| `cv-demod-agent.md` | Receiver/demodulator ownership instructions |
| `benchmark-agent.md` | Benchmark and documentation ownership instructions |

## `transmitter_sim/`

| File | Responsibility | Input | Output |
|---|---|---|---|
| `__init__.py` | Marks directory as Python package | — | Import context |
| `packet_encoder.py` | Packet framing and CRC | Node ID or 16-bit data; 20-bit packet for verification | 20-bit string, CRC string, node ID, verification result |
| `channel_model.py` | Synthetic rolling-shutter frame renderer | Node ID, distance, noise, phase, mode, seed | 1920×1080 BGR frame and packet metadata |
| `run_sim.py` | Interactive simulator GUI and atomic live publisher | OpenCV trackbar values | Live frame PNG plus HUD window |
| `export_dataset.py` | Generates fixed sample dataset | Dataset specification and seeds | Nine PNG files, manifest JSON, distance comparison PNG |

### `channel_model.py`

Main class: `RollingShutterSimulator`.

Important methods:

- `get_led_px_diameter(distance_m) -> float`: pinhole aperture diameter in pixels
- `get_packet_info(node_id) -> dict`: packet fields and timing metadata
- `render(...) -> np.ndarray`: complete synthetic BGR frame

The renderer adds the center transmitter, row-modulated packet bands, Gaussian profile, ambient/tail-light/clutter elements, optional unmodulated behavior, and sensor noise.

## `receiver_demod/`

| File | Responsibility | Input | Output |
|---|---|---|---|
| `__init__.py` | Marks directory as Python package | — | Import context |
| `stage1_roi.py` | Localize transmitter and estimate distance | BGR/grayscale frame | RoI bbox, grayscale crop, distance |
| `stage2_waveform.py` | Collapse 2D RoI to 1D signal | RoI crop | Float32 row waveform |
| `stage3_binarize.py` | Detrend and binarize waveform | 1D profile and stage settings | Baseline, detrended signal, threshold, binary array |
| `stage4_decoder.py` | Estimate stripe width, synchronize, decode, verify | Binary stream and frame context | Status, node fields, CRC fields, stripe width, packet |
| `demodulator.py` | Integrate all stages | BGR or grayscale frame | `DemodResult` dataclass |
| `hud_display.py` | Build 4-quadrant visualization | Frame and `DemodResult` | Composite NumPy image |
| `run_receiver.py` | Live and single-image command entry point | Live PNG path or PNG argument | HUD window, saved PNG, terminal telemetry |
| `batch_eval.py` | Validate sample frames | Ground-truth JSON and PNG files | Terminal report and optional pipeline figure |
| `CMakeLists.py` | C++ build placeholder configuration | CMake/OpenCV environment | No active C++ executable |

### `demodulator.py`

Main API:

```python
from receiver_demod.demodulator import OCCDemodulator

result = OCCDemodulator().demodulate(frame)
```

`DemodResult.status` identifies `LOCKED`, `CRC_ERROR`, `REJECTED (NO PREAMBLE)`, or `NO_ROI`.

## `shared/`

| Path | Responsibility | Input | Output |
|---|---|---|---|
| `protocol.json` | Shared packet, optical, camera, and IPC contract | — | Configuration consumed conceptually by multiple modules |
| `sample_frames/ground_truth.json` | Labels for synthetic sample frames | — | Node, distance, noise, packet, seed, mode metadata |
| `sample_frames/*.png` | Generated labeled sample frames | Export script | Visual and evaluation input |
| `live_stream/latest_frame.png` | Live transmitter-to-receiver IPC frame | Atomic transmitter writes | Latest frame read by live receiver |
| `schemas/` | Reserved location for formal schema; currently placeholder | — | None |
| `samples/` | Reserved sample directory; currently placeholder | — | None |

## `benchmarks/`

| File | Responsibility | Input | Output |
|---|---|---|---|
| `run_benchmarks.py` | Main distance, ablation, and headlight sweeps | Random seeds and numeric ranges | `results.json` and CSV |
| `eval_ber_vs_distance.py` | Focused Sweep A CLI | Frames per point, noise | CSV distance metrics |
| `plot_results.py` | Converts benchmark JSON into plots and summary table | `benchmarks/results.json` | PNG plots and markdown summary |
| `results.json` | Recorded structured benchmark metrics | Benchmark execution | Machine-readable result archive |
| `data/ber_results.csv` | Distance-sweep CSV | Sweep A | Spreadsheet/test data |
| `plots/` | Archive mirror for plots | Plot script | Mirror PNG |
| `__init__.py` | Marks package | — | Import context |

## `docs/`

| Path | Responsibility |
|---|---|
| `assets/summary_metrics.md` | Generated benchmark KPI summary |
| `assets/ber_prr_vs_distance.png` | Publication BER/PRR distance plot, if regenerated |
| `assets/detrending_ablation_snr.png` | Publication ablation plot, if regenerated |
| `assets/demod_pipeline_4stage.png` | Batch-evaluation 4-panel figure, if regenerated |
| `assets/sim_distance_comparison.png` | Dataset distance comparison strip, if regenerated |
| `math/` | Reserved for derivations |
| `presentation/` | Reserved for presentation artifacts |

## 10. Module Dependency Map

```text
transmitter_sim/packet_encoder.py
    ↑ used by channel_model, export_dataset, benchmarks

shared/protocol.json
    ↑ consulted as contract by generation and receiver modules

transmitter_sim/channel_model.py
    → synthetic PNG or NumPy frame
        → receiver_demod/demodulator.py
            → receiver_demod/hud_display.py
            → receiver_demod/batch_eval.py
            → benchmarks/run_benchmarks.py

benchmarks/results.json
    → benchmarks/plot_results.py
        → docs/assets/*.png
        → docs/assets/summary_metrics.md
```

## 11. Important Boundary Rules

- `transmitter_sim/` owns synthetic optics and generation.
- `receiver_demod/` owns only frame analysis and output interpretation.
- `benchmarks/` owns evaluation orchestration and plots.
- `shared/protocol.json` is a cross-module contract and should not change without coordinator sign-off.
- `PROJECT_STATUS.md`, `TASKS.md`, `ARCHITECTURE.md`, and `HANDOFF_LOG.md` are coordinator/root tracking files.
