"""
topview_renderer.py — 3D Bird's-Eye Top-View Renderer for Smart-City OCC
@sim-agent | FYP_Project/transmitter_sim/

Renders a live 3D-extruded overhead tactical map of the ego vehicle moving down
the smart-city street alongside oncoming headlight cars, a leading vehicle, and
roadside modulated OCC streetlights, plus the camera FOV & lock-range cone.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np


GROUND_Y_M: float = -0.75


def _world_to_ground(
    x_m: float,
    z_m: float,
    cx_px: float,
    y_ego_px: float,
    px_per_m: float,
) -> Tuple[int, int]:
    """Project (X, Z) on ground plane to pixel coordinates."""
    u = int(round(cx_px + x_m * px_per_m))
    v = int(round(y_ego_px - z_m * px_per_m))
    return u, v


def _world_to_3d_top(
    x_m: float,
    y_m: float,
    z_m: float,
    cx_px: float,
    y_ego_px: float,
    px_per_m: float,
) -> Tuple[int, int]:
    """Project (X, Y, Z) with balanced oblique 3D height extrusion above the road plane."""
    height_m = max(0.0, y_m - GROUND_Y_M)
    u = int(round(cx_px + x_m * px_per_m + height_m * 5.0))
    v = int(round(y_ego_px - z_m * px_per_m - height_m * 9.0))
    return u, v


def _draw_3d_car(
    canvas: np.ndarray,
    x_center_m: float,
    z_center_m: float,
    cx_px: float,
    y_ego_px: float,
    px_per_m: float,
    body_color: Tuple[int, int, int],
    roof_color: Tuple[int, int, int],
    facing_forward: bool = True,
    width_m: float = 1.85,
    length_m: float = 4.2,
    headlight_cone: bool = False,
    headlight_color: Tuple[int, int, int] = (170, 225, 255),
) -> None:
    """Draw a car in tilted 3D top-down perspective (shadow + chassis + extruded roof + lights)."""
    hw = width_m / 2.0
    hl = length_m / 2.0

    # Ground shadow
    sh_tl = _world_to_ground(x_center_m - hw - 0.12, z_center_m + hl + 0.15, cx_px, y_ego_px, px_per_m)
    sh_br = _world_to_ground(x_center_m + hw + 0.25, z_center_m - hl - 0.15, cx_px, y_ego_px, px_per_m)
    cv2.rectangle(canvas, sh_tl, sh_br, (14, 15, 18), -1)

    # Optional headlight beam cone on road
    if headlight_cone:
        dir_z = 1.0 if facing_forward else -1.0
        z_front = z_center_m + dir_z * hl
        z_far = z_front + dir_z * 9.5
        for side_x in (-hw * 0.65, hw * 0.65):
            p_src = _world_to_ground(x_center_m + side_x, z_front, cx_px, y_ego_px, px_per_m)
            p_f1 = _world_to_ground(x_center_m + side_x - 1.35, z_far, cx_px, y_ego_px, px_per_m)
            p_f2 = _world_to_ground(x_center_m + side_x + 1.35, z_far, cx_px, y_ego_px, px_per_m)
            cone = np.array([p_src, p_f1, p_f2], dtype=np.int32)
            overlay = canvas.copy()
            cv2.fillPoly(overlay, [cone], headlight_color)
            cv2.addWeighted(overlay, 0.14, canvas, 0.86, 0, canvas)

    # Lower chassis footprint (height ~0.45 m)
    y_body = GROUND_Y_M + 0.45
    b_tl = _world_to_3d_top(x_center_m - hw, y_body, z_center_m + hl, cx_px, y_ego_px, px_per_m)
    b_br = _world_to_3d_top(x_center_m + hw, y_body, z_center_m - hl, cx_px, y_ego_px, px_per_m)
    cv2.rectangle(canvas, b_tl, b_br, body_color, -1)
    cv2.rectangle(canvas, b_tl, b_br, (190, 200, 215), 1, cv2.LINE_AA)

    # Extruded cabin roof (height ~1.35 m)
    y_roof = GROUND_Y_M + 1.35
    r_w = hw * 0.78
    r_z0 = z_center_m - hl * 0.45 if facing_forward else z_center_m - hl * 0.35
    r_z1 = z_center_m + hl * 0.35 if facing_forward else z_center_m + hl * 0.45
    r_tl = _world_to_3d_top(x_center_m - r_w, y_roof, r_z1, cx_px, y_ego_px, px_per_m)
    r_br = _world_to_3d_top(x_center_m + r_w, y_roof, r_z0, cx_px, y_ego_px, px_per_m)

    # Connect roof corners to body corners for 3D pillar look
    b_r_tl = _world_to_3d_top(x_center_m - hw, y_body, z_center_m + hl * 0.65, cx_px, y_ego_px, px_per_m)
    b_r_tr = _world_to_3d_top(x_center_m + hw, y_body, z_center_m + hl * 0.65, cx_px, y_ego_px, px_per_m)
    b_r_bl = _world_to_3d_top(x_center_m - hw, y_body, z_center_m - hl * 0.65, cx_px, y_ego_px, px_per_m)
    b_r_br = _world_to_3d_top(x_center_m + hw, y_body, z_center_m - hl * 0.65, cx_px, y_ego_px, px_per_m)

    cv2.line(canvas, b_r_tl, r_tl, (120, 130, 145), 1, cv2.LINE_AA)
    cv2.line(canvas, b_r_tr, (r_br[0], r_tl[1]), (120, 130, 145), 1, cv2.LINE_AA)
    cv2.line(canvas, b_r_bl, (r_tl[0], r_br[1]), (120, 130, 145), 1, cv2.LINE_AA)
    cv2.line(canvas, b_r_br, r_br, (120, 130, 145), 1, cv2.LINE_AA)

    cv2.rectangle(canvas, r_tl, r_br, roof_color, -1)
    cv2.rectangle(canvas, r_tl, r_br, (220, 230, 240), 1, cv2.LINE_AA)

    # Front headlights & rear tail-lights
    z_front = z_center_m + (hl if facing_forward else -hl)
    z_rear = z_center_m + (-hl if facing_forward else hl)
    for sx in (-hw * 0.65, hw * 0.65):
        hl_pt = _world_to_3d_top(x_center_m + sx, y_body, z_front, cx_px, y_ego_px, px_per_m)
        tl_pt = _world_to_3d_top(x_center_m + sx, y_body, z_rear, cx_px, y_ego_px, px_per_m)
        cv2.circle(canvas, hl_pt, 4, (190, 245, 255), -1, cv2.LINE_AA)
        cv2.circle(canvas, tl_pt, 3, (50, 50, 230), -1, cv2.LINE_AA)


def render_topview(
    state: Dict[str, Any],
    rx_status: Optional[Dict[str, Any]] = None,
    width: int = 760,
    height: int = 860,
) -> np.ndarray:
    """
    Render the 3D bird's-eye top-down view from SmartCitySimulator world state.
    """
    canvas = np.full((height, width, 3), (20, 22, 26), dtype=np.uint8)

    ego_z_m = float(state.get("ego_z_m", 0.0))
    ego_speed_mps = float(state.get("ego_speed_mps", 0.0))
    sim_time_s = float(state.get("sim_time_s", 0.0))
    focal_px = float(state.get("focal_length_px", 1200.0))
    frame_w = float(state.get("frame_w", 1920.0))

    # World-to-screen mapping: isotropic meters-to-pixels showing Z in [-5.5m, +30.0m]
    z_min, z_max = -5.5, 30.0
    top_margin, bot_margin = 76, 56
    px_per_m = (height - top_margin - bot_margin) / (z_max - z_min)
    cx_px = width * 0.54  # slightly right-shifted so oncoming lane + labels fit cleanly
    y_ego_px = height - bot_margin + z_min * px_per_m

    # 1. Draw sidewalks / urban shoulders & road surface
    road_left_x, road_right_x = -4.2, 2.6
    rl_u, _ = _world_to_ground(road_left_x, 0.0, cx_px, y_ego_px, px_per_m)
    rr_u, _ = _world_to_ground(road_right_x, 0.0, cx_px, y_ego_px, px_per_m)
    cv2.rectangle(canvas, (0, top_margin), (rl_u, height - bot_margin), (28, 30, 36), -1)
    cv2.rectangle(canvas, (rr_u, top_margin), (width - 1, height - bot_margin), (28, 30, 36), -1)
    cv2.rectangle(canvas, (rl_u, top_margin), (rr_u, height - bot_margin), (38, 39, 43), -1)

    # Curbs
    cv2.line(canvas, (rl_u, top_margin), (rl_u, height - bot_margin), (120, 125, 135), 2)
    cv2.line(canvas, (rr_u, top_margin), (rr_u, height - bot_margin), (120, 125, 135), 2)

    # Scrolling world-distance grid markers (every 5 m relative to world Z)
    world_start = math.floor((ego_z_m + z_min) / 5.0) * 5.0
    z_world = world_start
    while z_world <= ego_z_m + z_max:
        z_rel = z_world - ego_z_m
        _, y_line = _world_to_ground(0.0, z_rel, cx_px, y_ego_px, px_per_m)
        if top_margin <= y_line <= height - bot_margin:
            cv2.line(canvas, (rl_u, y_line), (rr_u, y_line), (52, 54, 60), 1)
            cv2.putText(
                canvas,
                f"Z={z_world:.0f}m",
                (12, y_line + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (130, 140, 155),
                1,
                cv2.LINE_AA,
            )
        z_world += 5.0

    # Relative range rings ahead of camera (5m, 10m, 20m, 30m)
    for d_ring in (6.0, 12.0, 20.0, 30.0):
        _, y_ring = _world_to_ground(0.0, d_ring, cx_px, y_ego_px, px_per_m)
        if top_margin <= y_ring <= height - bot_margin:
            cv2.putText(
                canvas,
                f"+{d_ring:.0f}m",
                (rr_u + 8, y_ring + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (110, 180, 130) if d_ring == 6.0 else (120, 130, 145),
                1,
                cv2.LINE_AA,
            )

    # Scrolling dashed lane divider at X = -1.05m
    div_u, _ = _world_to_ground(-1.05, 0.0, cx_px, y_ego_px, px_per_m)
    dash_period = 6.0
    dash_len = 2.6
    offset = ego_z_m % dash_period
    z_d = -offset
    while z_d < z_max:
        _, y0 = _world_to_ground(-1.05, z_d, cx_px, y_ego_px, px_per_m)
        _, y1 = _world_to_ground(-1.05, z_d + dash_len, cx_px, y_ego_px, px_per_m)
        y0_c = max(top_margin, min(height - bot_margin, y0))
        y1_c = max(top_margin, min(height - bot_margin, y1))
        if y0_c > y1_c:
            cv2.line(canvas, (div_u, y0_c), (div_u, y1_c), (175, 185, 195), 2)
        z_d += dash_period

    # 2. Draw Camera Horizontal FOV Cone & Reliable OCC Lock Zone (<= 6.0 m)
    half_fov_tan = (frame_w * 0.5) / max(focal_px, 1.0)
    cam_pt = _world_to_ground(0.0, 0.0, cx_px, y_ego_px, px_per_m)

    fov_far_z = 36.0
    fov_l = _world_to_ground(-half_fov_tan * fov_far_z, fov_far_z, cx_px, y_ego_px, px_per_m)
    fov_r = _world_to_ground(half_fov_tan * fov_far_z, fov_far_z, cx_px, y_ego_px, px_per_m)
    fov_poly = np.array([cam_pt, fov_l, fov_r], dtype=np.int32)
    fov_overlay = canvas.copy()
    cv2.fillPoly(fov_overlay, [fov_poly], (130, 90, 35))
    cv2.addWeighted(fov_overlay, 0.16, canvas, 0.84, 0, canvas)
    cv2.line(canvas, cam_pt, fov_l, (170, 140, 60), 1, cv2.LINE_AA)
    cv2.line(canvas, cam_pt, fov_r, (170, 140, 60), 1, cv2.LINE_AA)

    # Reliable OCC lock zone (Z <= 6.0 m)
    lock_z = 6.0
    lock_l = _world_to_ground(-half_fov_tan * lock_z, lock_z, cx_px, y_ego_px, px_per_m)
    lock_r = _world_to_ground(half_fov_tan * lock_z, lock_z, cx_px, y_ego_px, px_per_m)
    lock_poly = np.array([cam_pt, lock_l, lock_r], dtype=np.int32)
    lock_overlay = canvas.copy()
    cv2.fillPoly(lock_overlay, [lock_poly], (50, 210, 70))
    cv2.addWeighted(lock_overlay, 0.25, canvas, 0.75, 0, canvas)
    cv2.line(canvas, lock_l, lock_r, (70, 230, 90), 1, cv2.LINE_AA)

    # 3. Draw Ego Car (center X = 0.0, Z = -1.6 so dashcam sits at Z = 0.0)
    _draw_3d_car(
        canvas,
        x_center_m=0.0,
        z_center_m=-1.5,
        cx_px=cx_px,
        y_ego_px=y_ego_px,
        px_per_m=px_per_m,
        body_color=(165, 115, 55),
        roof_color=(210, 155, 85),
        facing_forward=True,
        headlight_cone=True,
        headlight_color=(230, 240, 255),
    )
    ego_lbl_pt = _world_to_ground(-0.55, -4.3, cx_px, y_ego_px, px_per_m)
    cv2.putText(canvas, "EGO CAR", ego_lbl_pt, cv2.FONT_HERSHEY_SIMPLEX, 0.45, (235, 200, 120), 1, cv2.LINE_AA)

    # 4. Draw Lead Car (same lane ahead)
    lead = state.get("lead_car")
    if lead and z_min <= lead["z_m"] <= z_max:
        _draw_3d_car(
            canvas,
            x_center_m=float(lead["x_center_m"]),
            z_center_m=float(lead["z_m"]),
            cx_px=cx_px,
            y_ego_px=y_ego_px,
            px_per_m=px_per_m,
            body_color=(60, 65, 110),
            roof_color=(85, 90, 145),
            facing_forward=True,
            headlight_cone=False,
        )
        lp = _world_to_3d_top(float(lead["x_center_m"]) + 1.1, 0.6, float(lead["z_m"]), cx_px, y_ego_px, px_per_m)
        cv2.putText(canvas, f"LEAD ({lead['z_m']:.1f}m)", lp, cv2.FONT_HERSHEY_SIMPLEX, 0.40, (120, 130, 235), 1, cv2.LINE_AA)

    # 5. Draw Oncoming Headlight Cars (adjacent left lane moving down)
    oncoming = state.get("oncoming_cars", [])
    for car in sorted(oncoming, key=lambda c: c["z_m"], reverse=True):
        cz = float(car["z_m"])
        cx_c = float(car["x_center_m"])
        if not (z_min <= cz <= z_max):
            continue
        _draw_3d_car(
            canvas,
            x_center_m=cx_c,
            z_center_m=cz,
            cx_px=cx_px,
            y_ego_px=y_ego_px,
            px_per_m=px_per_m,
            body_color=(55, 85, 120),
            roof_color=(75, 115, 155),
            facing_forward=False,
            headlight_cone=True,
            headlight_color=(140, 220, 255),
        )
        lbl_pt = _world_to_ground(cx_c - 4.4, cz, cx_px, y_ego_px, px_per_m)
        cv2.putText(canvas, f"HL CAR ({cz:.1f}m)", (max(78, lbl_pt[0]), lbl_pt[1] + 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.40, (0, 205, 255), 1, cv2.LINE_AA)

    # 6. Draw 3D Streetlight Poles & Modulated LED Heads
    locked_id = None
    if rx_status and rx_status.get("status") == "LOCKED":
        locked_id = rx_status.get("node_id")

    streetlights = state.get("streetlights", [])
    for light in sorted(streetlights, key=lambda l: l["z_m"], reverse=True):
        lz = float(light["z_m"])
        lx = float(light["x_m"])
        ly = float(light["y_m"])
        nid = int(light["node_id"])
        if not (z_min <= lz <= z_max):
            continue

        side = 1.0 if lx >= 0 else -1.0
        base_pt = _world_to_ground(side * 2.45, lz, cx_px, y_ego_px, px_per_m)
        top_pole_pt = _world_to_3d_top(side * 2.45, ly + 0.15, lz, cx_px, y_ego_px, px_per_m)
        head_pt = _world_to_3d_top(lx, ly, lz, cx_px, y_ego_px, px_per_m)
        ground_proj_pt = _world_to_ground(lx, lz, cx_px, y_ego_px, px_per_m)

        # Ground drop line & shadow
        cv2.circle(canvas, base_pt, 4, (130, 135, 145), -1, cv2.LINE_AA)
        cv2.line(canvas, ground_proj_pt, head_pt, (55, 60, 68), 1, cv2.LINE_AA)
        # 3D mast pole & cantilever arm
        cv2.line(canvas, base_pt, top_pole_pt, (150, 160, 175), 3, cv2.LINE_AA)
        cv2.line(canvas, top_pole_pt, head_pt, (175, 185, 200), 2, cv2.LINE_AA)

        is_in_lock_zone = (0.5 <= lz <= 6.0)
        is_rx_locked = (locked_id is not None and nid == locked_id and lz <= 8.0) or (locked_id is None and is_in_lock_zone)

        if is_rx_locked:
            # Animated pulse ring + laser link to camera
            pulse_r = 12 + int(4 * (0.5 + 0.5 * math.sin(sim_time_s * 10.0)))
            cv2.line(canvas, cam_pt, head_pt, (60, 235, 90), 2, cv2.LINE_AA)
            cv2.circle(canvas, head_pt, pulse_r, (60, 235, 90), 2, cv2.LINE_AA)
            cv2.circle(canvas, head_pt, 7, (120, 255, 140), -1, cv2.LINE_AA)
            tag = f"TX ID:{nid} LOCKED ({lz:.1f}m)"
            tag_col = (80, 255, 120)
        else:
            cv2.circle(canvas, head_pt, 6, (235, 210, 90), -1, cv2.LINE_AA)
            tag = f"ID:{nid} ({lz:.1f}m)"
            tag_col = (210, 220, 230)

        tx_x = head_pt[0] + 14 if side > 0 else max(8, head_pt[0] - (195 if is_rx_locked else 135))
        cv2.putText(canvas, tag, (min(width - 185, tx_x), head_pt[1] + 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.43, tag_col, 1, cv2.LINE_AA)

    # 7. Top Telemetry Header & Bottom Legend
    cv2.rectangle(canvas, (0, 0), (width, top_margin), (14, 16, 20), -1)
    cv2.line(canvas, (0, top_margin), (width, top_margin), (70, 80, 95), 1)
    cv2.putText(canvas, "3D TOP-VIEW SMART-CITY MAP (SCREEN 3)", (14, 24),
                cv2.FONT_HERSHEY_SIMPLEX, 0.62, (120, 230, 255), 2, cv2.LINE_AA)

    rx_str = (
        f"RX LOCK: ID {locked_id}" if locked_id is not None
        else (f"RX: {rx_status.get('status')}" if rx_status else "GEO LOCK ZONE <= 6m")
    )
    rx_col = (80, 245, 110) if locked_id is not None else (210, 215, 225)
    cv2.putText(
        canvas,
        f"Ego Z: {ego_z_m:6.1f} m   Speed: {ego_speed_mps:4.1f} m/s   Oncoming Cars: {len(oncoming)}   |   {rx_str}",
        (14, 52),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.46,
        rx_col,
        1,
        cv2.LINE_AA,
    )

    # Footer legend
    fy = height - bot_margin
    cv2.rectangle(canvas, (0, fy), (width, height), (14, 16, 20), -1)
    cv2.line(canvas, (0, fy), (width, fy), (70, 80, 95), 1)
    cv2.circle(canvas, (22, fy + 28), 6, (100, 255, 130), -1)
    cv2.putText(canvas, "OCC Locked TX", (34, fy + 33), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (220, 230, 240), 1, cv2.LINE_AA)
    cv2.circle(canvas, (175, fy + 28), 6, (235, 210, 90), -1)
    cv2.putText(canvas, "OCC Out-of-Range", (187, fy + 33), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (220, 230, 240), 1, cv2.LINE_AA)
    cv2.circle(canvas, (365, fy + 28), 6, (170, 235, 255), -1)
    cv2.putText(canvas, "Unmodulated Headlight", (377, fy + 33), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (220, 230, 240), 1, cv2.LINE_AA)
    cv2.rectangle(canvas, (568, fy + 20), (584, fy + 34), (50, 210, 70), -1)
    cv2.putText(canvas, "FOV Lock Zone (<=6m)", (592, fy + 33), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (220, 230, 240), 1, cv2.LINE_AA)

    return canvas
