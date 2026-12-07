# Rolling Shutter OCC Localization Framework — Benchmark Summary Metrics

**Report Date:** 2026-12-07 11:06:07  
**Evaluation Protocol:** v1.1  
**Evaluator:** `@benchmark-agent`  

---

## 1. Headline Key Performance Indicators (KPIs)

| Performance Metric | Measured Value | Target / Requirement | Status |
| :--- | :--- | :--- | :--- |
| **In-Range Packet Reception Rate (d ≤ 5m)** | **98.9%** | ≥ 90.0% | **MET** |
| **Maximum Reliable Operating Range** | **5.0 m** | 20-bit packet ≥ 50px | **VERIFIED** |
| **Average End-to-End Latency** | **10.46 ms** | ≤ 25.0 ms | **MET (~95.6 FPS)** |
| **False-Positive Rejection (Headlights)**| **100.0%** | 100.0% | **MET (ZERO FALSE LOCKS)** |
| **Stage 3 Detrending Accuracy Gain** | **+92.5% avg** | > 0% | **PROVEN CRITICAL** |

---

## 2. Sweep A: Distance vs. Channel Reliability Table

Tested across distances `2m, 3m, 5m, 6m, 8m` and noise levels (σ=5, σ=10, σ=20, σ=30):

| Distance $d$ (m) | Projected LED Diameter $P_{px}$ | Packet Reception Rate (PRR) | Bit Error Rate (BER) | Mean Latency (ms) | Reliability Zone |
| :---: | :---: | :---: | :---: | :---: | :--- |
| 2.0 m | 150.0 px | 100.0% | 0.0000 | 15.89 ms | RELIABLE |
| 3.0 m | 100.0 px | 100.0% | 0.0000 | 12.83 ms | RELIABLE |
| 5.0 m | 60.0 px | 96.7% | 0.0333 | 10.24 ms | RELIABLE |
| 6.0 m | 50.0 px | 0.0% | 1.0000 | 6.69 ms | OUT_OF_RANGE |
| 8.0 m | 37.5 px | 0.0% | 1.0000 | 6.65 ms | OUT_OF_RANGE |

### Distance × Noise Breakdown

| Distance $d$ (m) | Noise $\sigma$ | PRR | BER | Locked / Total |
| :---: | :---: | :---: | :---: | :---: |
| 2.0 m | $\sigma = 5$ | 100.0% | 0.0000 | 15/15 |
| 2.0 m | $\sigma = 10$ | 100.0% | 0.0000 | 15/15 |
| 2.0 m | $\sigma = 20$ | 100.0% | 0.0000 | 15/15 |
| 2.0 m | $\sigma = 30$ | 100.0% | 0.0000 | 15/15 |
| 3.0 m | $\sigma = 5$ | 100.0% | 0.0000 | 15/15 |
| 3.0 m | $\sigma = 10$ | 100.0% | 0.0000 | 15/15 |
| 3.0 m | $\sigma = 20$ | 100.0% | 0.0000 | 15/15 |
| 3.0 m | $\sigma = 30$ | 100.0% | 0.0000 | 15/15 |
| 5.0 m | $\sigma = 5$ | 100.0% | 0.0000 | 15/15 |
| 5.0 m | $\sigma = 10$ | 86.7% | 0.1333 | 13/15 |
| 5.0 m | $\sigma = 20$ | 100.0% | 0.0000 | 15/15 |
| 5.0 m | $\sigma = 30$ | 100.0% | 0.0000 | 15/15 |
| 6.0 m | $\sigma = 5$ | 0.0% | 1.0000 | 0/15 |
| 6.0 m | $\sigma = 10$ | 0.0% | 1.0000 | 0/15 |
| 6.0 m | $\sigma = 20$ | 0.0% | 1.0000 | 0/15 |
| 6.0 m | $\sigma = 30$ | 0.0% | 1.0000 | 0/15 |
| 8.0 m | $\sigma = 5$ | 0.0% | 1.0000 | 0/15 |
| 8.0 m | $\sigma = 10$ | 0.0% | 1.0000 | 0/15 |
| 8.0 m | $\sigma = 20$ | 0.0% | 1.0000 | 0/15 |
| 8.0 m | $\sigma = 30$ | 0.0% | 1.0000 | 0/15 |

---

## 3. Sweep B: Stage 3 Detrending Ablation Summary

Tested at distance $d = 5.0\text{ m}$ across sensor noise levels $\sigma \in [0, 45]$:

| Noise Sigma $\sigma$ | With Baseline Detrending (Proposed) | Without Detrending (Raw Global Thresh) | Absolute Gain |
| :---: | :---: | :---: | :---: |
| $\sigma = 0$ | 95.0% | 0.0% | **+95.0%** |
| $\sigma = 5$ | 95.0% | 0.0% | **+95.0%** |
| $\sigma = 10$ | 90.0% | 0.0% | **+90.0%** |
| $\sigma = 15$ | 100.0% | 0.0% | **+100.0%** |
| $\sigma = 20$ | 90.0% | 0.0% | **+90.0%** |
| $\sigma = 25$ | 95.0% | 0.0% | **+95.0%** |
| $\sigma = 30$ | 80.0% | 0.0% | **+80.0%** |
| $\sigma = 35$ | 100.0% | 0.0% | **+100.0%** |
| $\sigma = 40$ | 100.0% | 0.0% | **+100.0%** |
| $\sigma = 45$ | 85.0% | 5.0% | **+80.0%** |

> [!NOTE]
> **Why Baseline Detrending is Essential:**  
> The 2D Gaussian beam intensity falloff causes rows near the luminaire perimeter to drop below global average intensity even when modulated in the high state (`OOK = 1.0`). Stage 3 envelope baseline subtraction removes this low-frequency spatial curvature, recovering up to **+100.0%** decoding accuracy in noisy channel conditions.

---

## 4. Sweep C: Ambient Light & Headlight False-Positive Rejection

- **Frames Tested:** 50 frames in `unmodulated_mode = True` across random distances (2m–8m) and noise (σ = 5–30).
- **False-Positive Locks:** 0 (0.0%).
- **Rejection Rate:** 100.0%.
- **Mechanism:** High-frequency stripe ripple analysis discriminates smooth unmodulated Gaussian headlights from high-frequency square-wave OOK modulation.

---

## 5. Visual Artifact Reference

- [ber_prr_vs_distance.png](file:///home/hirock/Desktop/FYP/codes/docs/assets/ber_prr_vs_distance.png) — Presentation PRR & BER curves
- [detrending_ablation_snr.png](file:///home/hirock/Desktop/FYP/codes/docs/assets/detrending_ablation_snr.png) — Baseline ablation comparison
- [demod_pipeline_4stage.png](file:///home/hirock/Desktop/FYP/codes/docs/assets/demod_pipeline_4stage.png) — 4-Stage visual pipeline breakdown
