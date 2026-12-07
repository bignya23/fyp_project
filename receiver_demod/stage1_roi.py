"""
stage1_roi.py — Stage 1: RoI Extraction & Transmitter Localization
@cv-demod-agent | FYP_Project/receiver_demod/

Performs:
  1. Grayscale conversion.
  2. Multi-thresholding + vertical morphological closing (merges OOK dark stripes).
  3. Contour detection and luminaire RoI localization.
  4. Active central region cropping to discard circular edge drop-off.
  5. Distance estimation via camera pinhole geometry: d = (f * D_real) / h_px.
"""

from __future__ import annotations
from typing import List, Optional, Tuple
import cv2
import numpy as np

# Optical parameters from shared/protocol.json
FOCAL_LENGTH_PX: float = 1200.0   # f (px)
PHYSICAL_DIAM_M: float = 0.25     # D_real (m)


def _bbox_overlaps(
    a: Tuple[int, int, int, int],
    b: Tuple[int, int, int, int],
    iou_thresh: float = 0.25,
) -> bool:
    """Return True if bounding box `a` significantly overlaps or shares a center with `b`."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix1 = max(ax, bx)
    iy1 = max(ay, by)
    ix2 = min(ax + aw, bx + bw)
    iy2 = min(ay + ah, by + bh)
    if ix2 > ix1 and iy2 > iy1:
        inter = (ix2 - ix1) * (iy2 - iy1)
        union = aw * ah + bw * bh - inter
        if union > 0 and (inter / float(union)) >= iou_thresh:
            return True

    acx, acy = ax + aw / 2.0, ay + ah / 2.0
    bcx, bcy = bx + bw / 2.0, by + bh / 2.0
    a_in_b = (bx <= acx <= bx + bw) and (by <= acy <= by + bh)
    b_in_a = (ax <= bcx <= ax + aw) and (ay <= bcy <= ay + ah)
    return a_in_b or b_in_a


def _crop_candidate(
    gray: np.ndarray,
    bbox: Tuple[int, int, int, int],
) -> Tuple[Tuple[int, int, int, int], np.ndarray, float]:
    """Crop the inner active stripe region for a candidate bbox and estimate distance."""
    h_frame, w_frame = gray.shape[:2]
    x, y, w, h = bbox

    # Estimate distance using pinhole camera model
    estimated_dist_m = (PHYSICAL_DIAM_M * FOCAL_LENGTH_PX) / float(max(h, 1))

    # Crop inner active stripe region: discard outer 20% on left and right
    # to avoid circular Gaussian beam edge drop-off and maximize SNR
    shrink_x = max(int(w * 0.20), 1)
    xi = max(x + shrink_x, 0)
    yi = max(y, 0)
    wi = max(w - 2 * shrink_x, 4)
    hi = max(h, 4)

    xi = min(xi, w_frame - wi)
    yi = min(yi, h_frame - hi)

    roi_crop = gray[yi : yi + hi, xi : xi + wi].copy()
    return bbox, roi_crop, float(estimated_dist_m)


def extract_roi_candidates(
    frame: np.ndarray,
    min_area_px: int = 15,
    max_area_frac: float = 0.25,
) -> List[Tuple[Tuple[int, int, int, int], np.ndarray, float]]:
    """
    Locates all candidate light-source RoIs in the frame, ordered by threshold tier
    and proximity to the frame center, with overlapping duplicates removed.

    Returns
    -------
    list of (roi_bbox, roi_crop, estimated_dist_m)
    """
    if frame.ndim == 3:
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    else:
        gray = frame.copy()

    h_frame, w_frame = gray.shape[:2]
    cx_frame = w_frame // 2  # 960
    cy_frame = h_frame // 2  # 540

    # Mask out bottom banner overlay if present (y >= 1000) so label text
    # doesn't interfere with luminaire localization
    search_gray = gray.copy()
    if h_frame >= 1000:
        search_gray[1000:, :] = 0

    collected_bboxes: List[Tuple[int, int, int, int]] = []

    # Light 3x3 Gaussian blur on detection copy only to suppress pixel shot noise
    blurred = cv2.GaussianBlur(search_gray, (3, 3), 0)
    kernel_open = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 35))

    # Try decreasing brightness thresholds and return all valid light contours
    # from the first threshold tier that yields detections.
    for thresh in [40, 30, 25, 20]:
        _, mask = cv2.threshold(blurred, thresh, 255, cv2.THRESH_BINARY)

        # Suppress isolated noise spikes before merging dark OOK stripes
        opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel_open)
        # Vertical morphological closing: merges horizontal dark stripes into a solid blob
        closed = cv2.morphologyEx(opened, cv2.MORPH_CLOSE, kernel_close)

        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue

        tier_candidates = []
        for cnt in contours:
            x, y, w, h = cv2.boundingRect(cnt)
            area = w * h
            if area < min_area_px or area > (w_frame * h_frame * max_area_frac):
                continue
            ar = w / float(h)
            if not (0.25 <= ar <= 4.0):
                continue
            dist = np.hypot((x + w / 2.0) - cx_frame, (y + h / 2.0) - cy_frame)
            tier_candidates.append((dist, (x, y, w, h)))

        if tier_candidates:
            tier_candidates.sort(key=lambda item: item[0])
            for _, bbox in tier_candidates:
                if not any(_bbox_overlaps(bbox, existing) for existing in collected_bboxes):
                    collected_bboxes.append(bbox)
            break

    # Fallback if no contour was picked up (e.g. extremely faint or saturated)
    if not collected_bboxes:
        win_w, win_h = 100, 100
        x0 = max(cx_frame - win_w // 2, 0)
        y0 = max(cy_frame - win_h // 2, 0)
        center_patch = search_gray[y0 : y0 + win_h, x0 : x0 + win_w]
        if center_patch.max() > 10:
            collected_bboxes.append((x0, y0, win_w, win_h))

    return [_crop_candidate(gray, bbox) for bbox in collected_bboxes]


def extract_roi(
    frame: np.ndarray,
    min_area_px: int = 15,
    max_area_frac: float = 0.25,
) -> Tuple[Optional[Tuple[int, int, int, int]], Optional[np.ndarray], float]:
    """
    Locates the primary streetlight LED in the frame and crops its inner stripe region.

    Parameters
    ----------
    frame : np.ndarray
        Input 1920x1080 BGR or Grayscale frame.
    min_area_px : int
        Minimum contour bounding box area to accept.
    max_area_frac : float
        Maximum fraction of frame area to prevent full-frame false matches.

    Returns
    -------
    roi_bbox : Optional[Tuple[int, int, int, int]]
        Bounding box (x, y, w, h) in original frame coordinates, or None.
    roi_crop : Optional[np.ndarray]
        Cropped active stripe region, or None.
    estimated_dist_m : float
        Estimated distance in metres based on observed RoI height.
    """
    candidates = extract_roi_candidates(
        frame, min_area_px=min_area_px, max_area_frac=max_area_frac
    )
    if not candidates:
        return None, None, 0.0
    return candidates[0]
