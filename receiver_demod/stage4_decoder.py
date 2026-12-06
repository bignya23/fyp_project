"""
stage4_decoder.py — Stage 4: Stripe Width, Preamble Sync & Bit Recovery
@cv-demod-agent | FYP_Project/receiver_demod/

Performs:
  1. Headlight / Unmodulated light detection & false-positive rejection.
  2. Stripe width estimation from run-length analysis (pixels per bit).
  3. Preamble synchronization against '10101010' (0xAA).
  4. Bit sampling, Node ID payload recovery, and CRC-4-ITU integrity verification.
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Optional, Tuple
import cv2
import numpy as np

PREAMBLE_STR: str = "10101010"
PACKET_BITS: int = 20
CRC4_POLY: int = 0x03  # CRC-4-ITU lower nibble (x^4 + x + 1 => 0x13 & 0x0F)
CRC4_INIT: int = 0x00
CRC4_XOR: int = 0x00


def _load_baseline_px_per_bit() -> float:
    """Load nominal pixels-per-bit from shared/protocol.json (fallback 2.5)."""
    proto_path = Path(__file__).resolve().parent.parent / "shared" / "protocol.json"
    try:
        data = json.loads(proto_path.read_text(encoding="utf-8"))
        led = data["led_specs"]
        f_led = float(led["led_modulation_freq_hz"])
        t_row_us = float(led["row_readout_time_us"])
        return 1.0 / (f_led * t_row_us * 1e-6)
    except Exception:
        return 2.5


BASELINE_PX_PER_BIT: float = _load_baseline_px_per_bit()


def compute_crc4(data_bits: str) -> str:
    """
    Computes standard CRC-4-ITU over a 16-bit binary string ([PREAMBLE + NODE_ID]).
    Matches transmitter_sim/packet_encoder.py exactly.
    """
    bits = data_bits.replace(" ", "")
    padded = bits + "0000"  # 4-bit flush
    reg = CRC4_INIT
    for bit_char in padded:
        bit = int(bit_char)
        msb = (reg >> 3) & 1
        reg = ((reg << 1) & 0xF) | bit
        if msb:
            reg ^= CRC4_POLY
    return format(reg ^ CRC4_XOR, "04b")


def build_full_packet(node_id: int) -> str:
    """Returns the full 20-bit packet string for a given node_id."""
    nid_bits = format(node_id, "08b")
    crc_bits = compute_crc4(PREAMBLE_STR + nid_bits)
    return PREAMBLE_STR + nid_bits + crc_bits


def is_headlight(
    raw_frame: np.ndarray,
    raw_1d: np.ndarray,
    detrended: np.ndarray,
    roi_bbox: Optional[Tuple[int, int, int, int]] = None,
) -> bool:
    """
    Detects if the luminaire is an unmodulated headlight (static DC lamp).
    An unmodulated headlight has a smooth unimodal Gaussian profile with no
    high-frequency stripe ripple and a warm-tinted color spectrum (B/G < 0.990).
    """
    # Check 1: Physical optical ripple analysis
    # Headlights are smooth Gaussian sources with near-zero high-frequency ripple
    if len(detrended) >= 15 and len(raw_1d) >= 15:
        smooth = cv2.GaussianBlur(detrended.reshape(-1, 1), (1, 7), 0).flatten()
        ripple = detrended - smooth
        ripple_std = float(np.std(ripple))
        if raw_1d.max() > 60 and ripple_std < 2.5:
            return True

    # Check 2: Color ratio check on unclipped bright pixels inside the RoI
    # Headlights in channel_model are warm-tinted (B=0.95*I, G=1.00*I => B/G ~ 0.95)
    # Modulated streetlamps are cool-white (B=1.00*I, G=0.98*I => B/G ~ 1.02)
    if raw_frame.ndim == 3:
        if roi_bbox is not None:
            rx, ry, rw, rh = roi_bbox
        else:
            h_f, w_f = raw_frame.shape[:2]
            rx, ry, rw, rh = max(w_f // 2 - 50, 0), max(h_f // 2 - 50, 0), 100, 100
        roi_bgr = raw_frame[ry : ry + rh, rx : rx + rw]
        if roi_bgr.size > 0:
            b_ch = roi_bgr[:, :, 0].astype(np.float32)
            g_ch = roi_bgr[:, :, 1].astype(np.float32)
            valid = ((b_ch + g_ch) * 0.5 > 80.0) & (g_ch < 245.0) & (b_ch < 245.0)
            if int(valid.sum()) >= 10:
                b_val = float(b_ch[valid].mean())
                g_val = float(g_ch[valid].mean())
                if (b_val / max(g_val, 1e-3)) < 0.990:
                    return True

    return False


def estimate_stripe_width(binary_array: np.ndarray) -> float:
    """
    Estimates fundamental symbol width W_bit from run-length analysis.
    """
    if len(binary_array) < 2:
        return BASELINE_PX_PER_BIT

    runs = []
    curr = binary_array[0]
    count = 1
    for b in binary_array[1:]:
        if b == curr:
            count += 1
        else:
            runs.append(count)
            curr = b
            count = 1
    runs.append(count)

    if not runs:
        return BASELINE_PX_PER_BIT

    med = float(np.median(runs))
    return med if (1.5 <= med <= 32.0) else BASELINE_PX_PER_BIT


def _sample_bit_stream(detrended: np.ndarray, ppb: float) -> Tuple[str, float]:
    """
    Synchronize sub-pixel symbol clock phase in [0, ppb) by maximizing bit-cell
    energy across detrended rows and return (sampled_bit_string, best_start_px).
    """
    n = len(detrended)
    best_energy = -1.0
    best_bits = ""
    best_start = 0.0

    for s in np.linspace(0.0, ppb, 25, endpoint=False):
        n_bits = int(np.floor((n - s) / ppb))
        if n_bits < PACKET_BITS:
            continue

        vals = []
        valid = True
        for k in range(n_bits):
            lo_r = max(int(np.ceil(s + k * ppb - 1e-6)), 0)
            hi_r = min(int(np.ceil(s + (k + 1) * ppb - 1e-6)), n)
            if hi_r <= lo_r:
                valid = False
                break
            vals.append(float(np.mean(detrended[lo_r:hi_r])))

        if not valid or len(vals) < PACKET_BITS:
            continue

        energy = float(np.mean(np.abs(vals)))
        if energy > best_energy:
            best_energy = energy
            best_bits = "".join("1" if v >= 0.0 else "0" for v in vals)
            best_start = float(s)

    return best_bits, best_start


def decode_packet(
    raw_frame: np.ndarray,
    raw_1d: np.ndarray,
    detrended: np.ndarray,
    binary_array: np.ndarray,
    estimated_dist_m: float,
    roi_bbox: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[str, Optional[int], str, str, bool, float, int, str]:
    """
    Decodes the bitstream, performs preamble sync, verifies CRC-4-ITU, and returns status.

    Returns
    -------
    status : str ("LOCKED" | "CRC_ERROR" | "OUT_OF_RANGE" | "REJECTED (NO PREAMBLE)")
    node_id : Optional[int]
    node_id_bits : str
    crc_bits : str
    crc_valid : bool
    stripe_width_px : float
    preamble_offset : int
    packet_bits : str
    """
    # 1. Unmodulated headlight rejection
    if is_headlight(raw_frame, raw_1d, detrended, roi_bbox=roi_bbox):
        return ("REJECTED (NO PREAMBLE)", None, "", "", False, 0.0, -1, "")

    # 2. Stripe width estimation
    stripe_px = estimate_stripe_width(binary_array)

    # 3. Minimum RoI height guard: require enough rows to capture a full 20-bit
    #    packet without cyclic wrap-around ambiguity on truncated fragments.
    ppb = BASELINE_PX_PER_BIT
    min_packet_rows = int(np.ceil(PACKET_BITS * ppb))
    n_rows = len(detrended)
    if n_rows < min_packet_rows or len(binary_array) < min_packet_rows:
        return ("OUT_OF_RANGE", None, "", "", False, stripe_px, -1, "")

    if roi_bbox is not None and (roi_bbox[2] < 6 or (roi_bbox[2] / float(max(roi_bbox[3], 1))) < 0.35):
        return ("REJECTED (NO PREAMBLE)", None, "", "", False, stripe_px, -1, "")

    # A modulated OOK square wave must have multiple transitions.
    # Without detrending, the low-frequency Gaussian envelope suppresses transitions.
    transitions = sum(1 for a, b in zip(binary_array[:-1], binary_array[1:]) if a != b)
    if transitions < 3:
        return ("REJECTED (NO PREAMBLE)", None, "", "", False, stripe_px, -1, "")

    # 4. Sub-pixel clock sync and bit-cell sampling
    sampled_bits, start_px = _sample_bit_stream(detrended, ppb)
    if len(sampled_bits) < PACKET_BITS:
        return ("OUT_OF_RANGE", None, "", "", False, stripe_px, -1, "")

    # 5. Search full 20-bit windows (preferring center-most on tie) for PREAMBLE
    #    and verify actual received CRC-4-ITU bits (supports all node IDs 0..255).
    mid_k = (len(sampled_bits) - PACKET_BITS) // 2
    offsets = sorted(range(len(sampled_bits) - PACKET_BITS + 1), key=lambda k: abs(k - mid_k))

    best_valid = None  # ((agreement, -dist_from_mid), packet_str, preamble_row)
    best_crc_fail = None  # ((agreement, -dist_from_mid), packet_str, preamble_row)

    for off in offsets:
        window_20 = sampled_bits[off : off + PACKET_BITS]
        for rot in range(PACKET_BITS):
            cand = window_20[rot:] + window_20[:rot]
            if cand[:8] != PREAMBLE_STR:
                continue

            preamble = cand[:8]
            node_id_bits = cand[8:16]
            rx_crc = cand[16:20]
            expected_crc = compute_crc4(preamble + node_id_bits)

            start_phase = (rot - off) % PACKET_BITS
            expected_stream = "".join(cand[(start_phase + j) % PACKET_BITS] for j in range(len(sampled_bits)))
            agree = sum(a == b for a, b in zip(sampled_bits, expected_stream))

            preamble_bit_idx = (off + rot) % len(sampled_bits)
            preamble_row = min(max(int(round(start_px + preamble_bit_idx * ppb)), 0), n_rows - 1)
            score_key = (agree, -abs(off - mid_k))

            if rx_crc == expected_crc:
                if best_valid is None or score_key > best_valid[0]:
                    best_valid = (score_key, cand, preamble_row)
            else:
                if best_crc_fail is None or score_key > best_crc_fail[0]:
                    best_crc_fail = (score_key, cand, preamble_row)

    if best_valid is not None:
        _, pkt, p_row = best_valid
        nid_bits = pkt[8:16]
        return (
            "LOCKED",
            int(nid_bits, 2),
            nid_bits,
            pkt[16:20],
            True,
            stripe_px,
            p_row,
            pkt,
        )

    if best_crc_fail is not None:
        _, pkt, p_row = best_crc_fail
        nid_bits = pkt[8:16]
        return (
            "CRC_ERROR",
            int(nid_bits, 2),
            nid_bits,
            pkt[16:20],
            False,
            stripe_px,
            p_row,
            pkt,
        )

    return ("REJECTED (NO PREAMBLE)", None, "", "", False, stripe_px, -1, "")
