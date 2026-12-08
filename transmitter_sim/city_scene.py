"""
city_scene.py — 3D Smart-City Moving Car & Multi-Light OCC Simulator
@sim-agent | FYP_Project/transmitter_sim/

Simulates a dashboard rolling-shutter CMOS camera mounted on a vehicle driving
through a smart city at night with:
  1. Multiple overhead modulated OCC streetlights (each transmitting a 20-bit
     cyclic packet [PREAMBLE + NODE_ID + CRC-4-ITU] with independent phase).
  2. Multiple oncoming vehicles with bright warm-white unmodulated headlights
     and distant preceding vehicle red tail-lights (interference sources).
  3. 3D-to-2D pinhole perspective projection of road, lane dividers, poles,
     skyline silhouettes, and dynamic luminaire pixel diameters.

All optical physics (pinhole projection, Gaussian beam falloff, OOK contrast,
row readout timing, and noise) remain strictly compliant with shared/protocol.json.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from transmitter_sim.channel_model import (
    BASELINE_PX_PER_BIT,
    FOCAL_LENGTH_PX,
    FRAME_H,
    FRAME_W,
    OOK_HIGH,
    OOK_LOW,
    PHYSICAL_DIAMETER_M,
)
from transmitter_sim.packet_encoder import build_packet


@dataclass
class StreetlightNode:
    """A 3D roadside/overhead OCC-modulated streetlight pole."""

    node_id: int
    x_m: float          # Lateral offset from lane center (+right, -left)
    y_m: float          # Height above camera optical axis (+up)
    z_m: float          # Forward distance ahead of ego car
    phase_shift_px: float = 0.0
    phase_rate_px_per_s: float = 45.0


@dataclass
class OncomingVehicle:
    """An oncoming car in the adjacent lane carrying two unmodulated headlights."""

    x_center_m: float   # Lateral lane center (negative = oncoming left lane)
    y_m: float          # Headlight height relative to camera optical axis
    z_m: float          # Forward distance ahead of ego car
    speed_mps: float    # Oncoming travel speed toward ego camera
    track_width_m: float = 1.45


@dataclass
class TailLightPair:
    """A leading vehicle ahead in the same lane with red unmodulated tail-lights."""

    x_center_m: float
    y_m: float
    z_m: float
    speed_mps: float
    track_width_m: float = 1.40


@dataclass
class ProjectedLightInfo:
    """2D projection metadata for a rendered light source in the current frame."""

    kind: str           # "occ_streetlight" | "headlight" | "taillight"
    node_id: Optional[int]
    cx: int
    cy: int
    distance_m: float
    led_px_diameter: float
    unmodulated: bool
    phase_shift_px: int = 0
    packet_bits: str = ""


@dataclass
class CityFrameMetadata:
    """Structured ground truth and telemetry for a single simulated city frame."""

    ego_z_m: float
    ego_speed_mps: float
    sim_time_s: float
    lights: List[ProjectedLightInfo] = field(default_factory=list)

    @property
    def nearest_occ(self) -> Optional[ProjectedLightInfo]:
        occs = [l for l in self.lights if l.kind == "occ_streetlight"]
        return min(occs, key=lambda l: l.distance_m) if occs else None

    @property
    def active_occ_nodes(self) -> List[int]:
        return [l.node_id for l in self.lights if l.kind == "occ_streetlight" and l.node_id is not None]

    @property
    def headlight_count(self) -> int:
        return sum(1 for l in self.lights if l.kind == "headlight")


class SmartCitySimulator:
    """
    Time-stepping 3D smart-city rolling-shutter OCC scene generator.
    """

    def __init__(
        self,
        node_cycle: Optional[List[int]] = None,
        ego_speed_mps: float = 4.0,
        num_oncoming_cars: int = 2,
        streetlight_spacing_m: float = 6.5,
        pixels_per_bit: Optional[float] = None,
        seed: Optional[int] = 42,
    ):
        self.node_cycle: List[int] = node_cycle if node_cycle else [105, 208, 42, 177]
        self.ego_speed_mps: float = float(ego_speed_mps)
        self.streetlight_spacing_m: float = float(streetlight_spacing_m)
        self.pixels_per_bit: float = float(pixels_per_bit) if pixels_per_bit else BASELINE_PX_PER_BIT
        self._rng = np.random.default_rng(seed)

        self.cx_cam: float = FRAME_W / 2.0  # 960.0
        self.cy_cam: float = FRAME_H / 2.0  # 540.0 (horizon line)

        self.ego_z_m: float = 0.0
        self.sim_time_s: float = 0.0
        self._packet_cache: Dict[int, np.ndarray] = {}

        # Build static night-sky + distant city skyline backdrop (float32 BGR)
        self._skyline_backdrop = self._build_skyline_backdrop()

        # Initialize 8 streetlights ahead in a wrapping corridor [3.2m .. ~55m]
        self.streetlights: List[StreetlightNode] = []
        self._init_streetlights(count=8)

        # Initialize oncoming cars + 1 leading car ahead
        self.oncoming_cars: List[OncomingVehicle] = []
        self.set_num_oncoming_cars(num_oncoming_cars)
        self.lead_car = TailLightPair(x_center_m=0.15, y_m=-0.38, z_m=32.0, speed_mps=3.8)

    # ------------------------------------------------------------------
    # Scene Initialization & State Stepping
    # ------------------------------------------------------------------

    def _init_streetlights(self, count: int) -> None:
        self.streetlights.clear()
        for idx in range(count):
            nid = self.node_cycle[idx % len(self.node_cycle)]
            side = 1.0 if (idx % 2 == 0) else -1.0
            self.streetlights.append(
                StreetlightNode(
                    node_id=nid,
                    x_m=side * 1.10,
                    y_m=1.05,
                    z_m=3.2 + idx * self.streetlight_spacing_m,
                    phase_shift_px=float(self._rng.uniform(0.0, 20.0 * self.pixels_per_bit)),
                    phase_rate_px_per_s=float(self._rng.uniform(35.0, 75.0)),
                )
            )

    def set_num_oncoming_cars(self, num_cars: int) -> None:
        """Adjust number of oncoming headlight-equipped vehicles in real time."""
        num_cars = max(0, int(num_cars))
        while len(self.oncoming_cars) < num_cars:
            idx = len(self.oncoming_cars)
            z_start = 10.0 + idx * 14.0 + float(self._rng.uniform(-2.0, 2.0))
            self.oncoming_cars.append(
                OncomingVehicle(
                    x_center_m=-2.15 + float(self._rng.uniform(-0.25, 0.25)),
                    y_m=-0.36,
                    z_m=z_start,
                    speed_mps=float(self._rng.uniform(6.0, 11.0)),
                )
            )
        if len(self.oncoming_cars) > num_cars:
            self.oncoming_cars = self.oncoming_cars[:num_cars]

    def step(self, dt_s: float) -> None:
        """Advance vehicle motion, oncoming traffic, and asynchronous TX phases."""
        dt_s = max(0.0, float(dt_s))
        self.sim_time_s += dt_s
        dz_ego = self.ego_speed_mps * dt_s
        self.ego_z_m += dz_ego

        packet_cycle_px = 20.0 * self.pixels_per_bit
        total_span = len(self.streetlights) * self.streetlight_spacing_m

        # Advance streetlights toward camera; recycle passed lamps to far end
        for light in self.streetlights:
            light.z_m -= dz_ego
            light.phase_shift_px = (light.phase_shift_px + light.phase_rate_px_per_s * dt_s) % packet_cycle_px
            if light.z_m < 2.6:
                light.z_m += total_span

        # Advance oncoming cars toward camera; respawn behind traffic corridor
        for car in self.oncoming_cars:
            car.z_m -= (self.ego_speed_mps + car.speed_mps) * dt_s
            if car.z_m < 2.8:
                car.z_m = float(self._rng.uniform(42.0, 64.0))
                car.x_center_m = -2.15 + float(self._rng.uniform(-0.30, 0.30))
                car.speed_mps = float(self._rng.uniform(6.0, 11.0))

        # Keep lead car gently oscillating in far distance (same lane)
        self.lead_car.z_m += (self.lead_car.speed_mps - self.ego_speed_mps) * dt_s
        if self.lead_car.z_m < 18.0:
            self.lead_car.z_m = 40.0
        elif self.lead_car.z_m > 55.0:
            self.lead_car.z_m = 28.0

    # ------------------------------------------------------------------
    # 3D Projection & Geometry
    # ------------------------------------------------------------------

    def project_point(self, x_m: float, y_m: float, z_m: float) -> Optional[Tuple[int, int, float]]:
        """Project 3D point (X, Y, Z) into (u_px, v_px, led_px_diameter)."""
        if z_m <= 0.5:
            return None
        u = int(round(self.cx_cam + FOCAL_LENGTH_PX * (x_m / z_m)))
        v = int(round(self.cy_cam - FOCAL_LENGTH_PX * (y_m / z_m)))
        p_px = max((PHYSICAL_DIAMETER_M * FOCAL_LENGTH_PX) / z_m, 4.0)
        return u, v, p_px

    def _get_packet_levels(self, node_id: int) -> np.ndarray:
        """Cached lookup of OOK intensity levels for a 20-bit packet."""
        if node_id not in self._packet_cache:
            pkt = build_packet(node_id)
            self._packet_cache[node_id] = np.array(
                [OOK_HIGH if b == "1" else OOK_LOW for b in pkt],
                dtype=np.float32,
            )
        return self._packet_cache[node_id]

    # ------------------------------------------------------------------
    # Urban Night Backdrop & Perspective Road Rendering
    # ------------------------------------------------------------------

    def _build_skyline_backdrop(self) -> np.ndarray:
        """Pre-render visible twilight urban sky + city skyline (all <= 30 gray, well below Stage 1 thresh=40)."""
        canvas = np.zeros((FRAME_H, FRAME_W, 3), dtype=np.float32)
        # Twilight blue-grey gradient (gray ~17 at top -> ~26 near horizon)
        yy = np.arange(FRAME_H, dtype=np.float32)[:, None]
        sky_t = np.clip(yy[: int(self.cy_cam)] / max(self.cy_cam, 1.0), 0.0, 1.0)
        canvas[: int(self.cy_cam), :, 0] = 28.0 + 10.0 * sky_t   # B
        canvas[: int(self.cy_cam), :, 1] = 17.0 + 8.0 * sky_t    # G
        canvas[: int(self.cy_cam), :, 2] = 13.0 + 11.0 * sky_t   # R

        # Ground outside road shoulders (gray ~20)
        canvas[int(self.cy_cam) :, :] = [21.0, 19.0, 20.0]

        # Subtle horizon glow (adds at most +4 => horizon sky stays <= 29 gray)
        horizon_glow = np.exp(-((yy - self.cy_cam) ** 2) / (2.0 * 95.0 ** 2)) * 4.0
        canvas[:, :, 0] += horizon_glow * 0.7
        canvas[:, :, 1] += horizon_glow * 0.85
        canvas[:, :, 2] += horizon_glow * 1.05

        # City skyline building silhouettes along left & right sides
        skyline_rng = np.random.default_rng(1234)
        for side in (-1, 1):
            bx = 0 if side < 0 else FRAME_W - 680
            for _ in range(14):
                bw = int(skyline_rng.integers(55, 135))
                bh = int(skyline_rng.integers(75, 275))
                x0 = int(bx + skyline_rng.integers(0, 540))
                y0 = int(self.cy_cam - bh)
                y1 = int(self.cy_cam)
                shade = float(skyline_rng.uniform(13.0, 19.0))
                cv2.rectangle(
                    canvas,
                    (x0, y0),
                    (min(x0 + bw, FRAME_W - 1), y1),
                    (shade + 4.0, shade + 1.0, shade),
                    -1,
                )
                # Subtle roofline highlight
                cv2.rectangle(
                    canvas,
                    (x0, y0),
                    (min(x0 + bw, FRAME_W - 1), y1),
                    (shade + 8.0, shade + 5.0, shade + 4.0),
                    1,
                )
                # Visible building windows (kept <= 29 gray so Stage 1 thresh=40 never triggers)
                for wy in range(y0 + 18, y1 - 15, 26):
                    for wx in range(x0 + 12, min(x0 + bw - 12, FRAME_W - 12), 22):
                        if skyline_rng.random() < 0.30:
                            win_col = (24.0, 28.0, 31.0) if skyline_rng.random() < 0.7 else (30.0, 27.0, 22.0)
                            cv2.rectangle(canvas, (wx, wy), (wx + 6, wy + 8), win_col, -1)

        return canvas

    def _draw_road_perspective(self, canvas: np.ndarray) -> None:
        """Draw urban asphalt road, curbs, animated dashed lane divider, and shoulders."""
        hz = int(self.cy_cam)
        cx = int(self.cx_cam)

        # Sidewalk / urban curbs
        road_poly = np.array(
            [
                [cx - 95, hz],
                [cx + 95, hz],
                [FRAME_W - 40, FRAME_H - 1],
                [40, FRAME_H - 1],
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(canvas, [road_poly], (23.0, 22.0, 24.0))

        # Visible curb / shoulder lines
        cv2.line(canvas, (cx - 90, hz), (80, FRAME_H - 1), (31.0, 32.0, 34.0), 2, cv2.LINE_AA)
        cv2.line(canvas, (cx + 90, hz), (FRAME_W - 80, FRAME_H - 1), (31.0, 32.0, 34.0), 2, cv2.LINE_AA)

        # Subtle center lane asphalt sheen
        sheen_poly = np.array(
            [
                [cx - 35, hz],
                [cx + 35, hz],
                [cx + 340, FRAME_H - 1],
                [cx - 340, FRAME_H - 1],
            ],
            dtype=np.int32,
        )
        cv2.fillPoly(canvas, [sheen_poly], (25.0, 24.0, 27.0))

        # Animated dashed lane divider between ego lane and oncoming lane
        dash_period = 6.0
        dash_len = 2.6
        offset = self.ego_z_m % dash_period
        z = max(2.2, dash_period - offset)
        while z < 55.0:
            z0 = z
            z1 = z + dash_len
            p0 = self.project_point(-1.05, -0.75, z0)
            p1 = self.project_point(-1.05, -0.75, z1)
            if p0 and p1:
                u0, v0, _ = p0
                u1, v1, _ = p1
                if hz <= v1 < FRAME_H and hz <= v0 < FRAME_H:
                    cv2.line(canvas, (u0, v0), (u1, v1), (30.0, 32.0, 34.0), 3, cv2.LINE_AA)
            z += dash_period

    def _draw_lamp_pole(self, canvas: np.ndarray, light: StreetlightNode, u: int, v: int) -> None:
        """Draw a visible metallic pole and mast arm connecting the streetlight to the curb."""
        side = 1.0 if light.x_m >= 0 else -1.0
        pole_base = self.project_point(side * 2.4, -0.75, light.z_m)
        pole_top = self.project_point(side * 2.4, light.y_m + 0.15, light.z_m)
        if pole_base and pole_top:
            bx, by, _ = pole_base
            tx, ty, _ = pole_top
            if -100 <= bx <= FRAME_W + 100:
                cv2.line(canvas, (bx, min(by, FRAME_H - 1)), (tx, max(ty, 0)), (32.0, 34.0, 36.0), 3, cv2.LINE_AA)
                cv2.line(canvas, (tx, max(ty, 0)), (u, max(v, 0)), (34.0, 36.0, 38.0), 2, cv2.LINE_AA)

    # ------------------------------------------------------------------
    # Fast Patch-Based Optical Rendering (Exact Match to channel_model.py)
    # ------------------------------------------------------------------

    def _add_occ_patch(
        self,
        canvas: np.ndarray,
        cx: int,
        cy: int,
        led_px_diameter: float,
        node_id: int,
        phase_shift_px: float,
    ) -> bool:
        """Render OOK-striped LED disc directly onto the bounding patch in canvas."""
        radius = led_px_diameter / 2.0
        r_int = int(math.ceil(radius)) + 2
        x0, x1 = max(0, cx - r_int), min(FRAME_W, cx + r_int + 1)
        y0, y1 = max(0, cy - r_int), min(FRAME_H, cy + r_int + 1)
        if x1 <= x0 or y1 <= y0:
            return False

        yy, xx = np.ogrid[y0:y1, x0:x1]
        dist2 = ((xx - cx) ** 2 + (yy - cy) ** 2).astype(np.float32)
        disc = (dist2 <= radius ** 2).astype(np.float32)

        sigma = max(led_px_diameter / 4.0, 1.5)
        gaussian_mask = np.exp(-dist2 / (2.0 * sigma ** 2))

        row_indices = np.arange(y0, y1, dtype=np.float32)
        shifted = row_indices + float(phase_shift_px)
        bit_indices = (np.floor(shifted / self.pixels_per_bit).astype(np.int32)) % 20
        packet_levels = self._get_packet_levels(node_id)
        ook_row_map = packet_levels[bit_indices][:, np.newaxis]

        I_peak = 220.0
        intensity = I_peak * gaussian_mask * ook_row_map * disc

        patch = canvas[y0:y1, x0:x1]
        patch[:, :, 0] += intensity * 1.00  # B (cool-white LED)
        patch[:, :, 1] += intensity * 0.98  # G
        patch[:, :, 2] += intensity * 0.92  # R
        return True

    def _add_unmodulated_patch(
        self,
        canvas: np.ndarray,
        cx: int,
        cy: int,
        led_px_diameter: float,
        tint_bgr: Tuple[float, float, float] = (0.95, 1.00, 0.90),
        peak: float = 230.0,
        add_halo: bool = True,
    ) -> bool:
        """Render an unmodulated Gaussian lamp (headlight or tail-light) onto canvas."""
        radius = led_px_diameter / 2.0
        halo_pad = int(math.ceil(radius * 1.6)) if add_halo else 2
        r_int = int(math.ceil(radius)) + halo_pad
        x0, x1 = max(0, cx - r_int), min(FRAME_W, cx + r_int + 1)
        y0, y1 = max(0, cy - r_int), min(FRAME_H, cy + r_int + 1)
        if x1 <= x0 or y1 <= y0:
            return False

        yy, xx = np.ogrid[y0:y1, x0:x1]
        dist2 = ((xx - cx) ** 2 + (yy - cy) ** 2).astype(np.float32)
        disc = (dist2 <= radius ** 2).astype(np.float32)

        sigma = max(led_px_diameter / 4.0, 1.5)
        gaussian_mask = np.exp(-dist2 / (2.0 * sigma ** 2))
        intensity = peak * gaussian_mask * disc

        if add_halo:
            # Soft bloom (< 14 added on ~23 background => stays below thresh 40)
            sigma_halo = max(led_px_diameter * 0.85, 5.0)
            halo = 14.0 * np.exp(-dist2 / (2.0 * sigma_halo ** 2)) * (1.0 - disc)
            intensity = intensity + halo

        patch = canvas[y0:y1, x0:x1]
        patch[:, :, 0] += intensity * tint_bgr[0]
        patch[:, :, 1] += intensity * tint_bgr[1]
        patch[:, :, 2] += intensity * tint_bgr[2]
        return True

    def _draw_car_silhouette(
        self,
        canvas: np.ndarray,
        cx_left: int,
        cy_left: int,
        cx_right: int,
        cy_right: int,
        led_px: float,
    ) -> None:
        """Draw an oncoming car body + windshield + soft road headlight glow."""
        x0 = max(0, min(cx_left, cx_right) - int(led_px * 0.65))
        x1 = min(FRAME_W - 1, max(cx_left, cx_right) + int(led_px * 0.65))
        w = x1 - x0
        if w < 12:
            return
        y_bot = min(FRAME_H - 1, max(cy_left, cy_right) + int(led_px * 0.75))
        y_top = max(0, min(cy_left, cy_right) - int(w * 0.44))
        # Car body + subtle outline
        cv2.rectangle(canvas, (x0, y_top), (x1, y_bot), (18.0, 18.0, 21.0), -1)
        cv2.rectangle(canvas, (x0, y_top), (x1, y_bot), (30.0, 31.0, 34.0), 1)
        # Windshield
        cv2.rectangle(
            canvas,
            (x0 + int(w * 0.14), y_top + int((y_bot - y_top) * 0.14)),
            (x1 - int(w * 0.14), y_top + int((y_bot - y_top) * 0.48)),
            (32.0, 30.0, 26.0),
            -1,
        )
        # Soft road headlight beam reflection directly beneath bumper (kept <= 34)
        beam_y1 = min(FRAME_H - 1, y_bot + int(w * 0.65))
        if beam_y1 > y_bot + 4:
            beam_poly = np.array(
                [
                    [x0 + int(w * 0.1), y_bot],
                    [x1 - int(w * 0.1), y_bot],
                    [min(FRAME_W - 1, x1 + int(w * 0.45)), beam_y1],
                    [max(0, x0 - int(w * 0.45)), beam_y1],
                ],
                dtype=np.int32,
            )
            cv2.fillPoly(canvas, [beam_poly], (29.0, 31.0, 33.0))

    # ------------------------------------------------------------------
    # Full Frame Render
    # ------------------------------------------------------------------

    def render(
        self,
        noise_level: float = 5.0,
        add_halo: bool = True,
    ) -> Tuple[np.ndarray, CityFrameMetadata]:
        """
        Render the current 3D smart-city frame (1920x1080 uint8 BGR) and metadata.
        """
        canvas = self._skyline_backdrop.copy()
        self._draw_road_perspective(canvas)

        meta = CityFrameMetadata(
            ego_z_m=self.ego_z_m,
            ego_speed_mps=self.ego_speed_mps,
            sim_time_s=self.sim_time_s,
        )

        # 1. Render far-to-near oncoming cars (headlight pairs)
        for car in sorted(self.oncoming_cars, key=lambda c: c.z_m, reverse=True):
            left_proj = self.project_point(car.x_center_m - car.track_width_m / 2.0, car.y_m, car.z_m)
            right_proj = self.project_point(car.x_center_m + car.track_width_m / 2.0, car.y_m, car.z_m)
            if left_proj and right_proj:
                lu, lv, lp = left_proj
                ru, rv, rp = right_proj
                self._draw_car_silhouette(canvas, lu, lv, ru, rv, max(lp, rp))
                if self._add_unmodulated_patch(canvas, lu, lv, lp, add_halo=add_halo):
                    meta.lights.append(
                        ProjectedLightInfo(
                            kind="headlight",
                            node_id=None,
                            cx=lu,
                            cy=lv,
                            distance_m=car.z_m,
                            led_px_diameter=lp,
                            unmodulated=True,
                        )
                    )
                if self._add_unmodulated_patch(canvas, ru, rv, rp, add_halo=add_halo):
                    meta.lights.append(
                        ProjectedLightInfo(
                            kind="headlight",
                            node_id=None,
                            cx=ru,
                            cy=rv,
                            distance_m=car.z_m,
                            led_px_diameter=rp,
                            unmodulated=True,
                        )
                    )

        # 2. Render distant leading vehicle red tail-lights
        tl_l = self.project_point(self.lead_car.x_center_m - self.lead_car.track_width_m / 2.0, self.lead_car.y_m, self.lead_car.z_m)
        tl_r = self.project_point(self.lead_car.x_center_m + self.lead_car.track_width_m / 2.0, self.lead_car.y_m, self.lead_car.z_m)
        if tl_l and tl_r:
            for tu, tv, tp in (tl_l, tl_r):
                if self._add_unmodulated_patch(
                    canvas, tu, tv, tp, tint_bgr=(0.15, 0.15, 0.95), peak=185.0, add_halo=add_halo
                ):
                    meta.lights.append(
                        ProjectedLightInfo(
                            kind="taillight",
                            node_id=None,
                            cx=tu,
                            cy=tv,
                            distance_m=self.lead_car.z_m,
                            led_px_diameter=tp,
                            unmodulated=True,
                        )
                    )

        # 3. Render modulated overhead OCC streetlights (far to near)
        for light in sorted(self.streetlights, key=lambda l: l.z_m, reverse=True):
            proj = self.project_point(light.x_m, light.y_m, light.z_m)
            if not proj:
                continue
            u, v, led_px = proj
            self._draw_lamp_pole(canvas, light, u, v)
            if self._add_occ_patch(canvas, u, v, led_px, light.node_id, light.phase_shift_px):
                meta.lights.append(
                    ProjectedLightInfo(
                        kind="occ_streetlight",
                        node_id=light.node_id,
                        cx=u,
                        cy=v,
                        distance_m=light.z_m,
                        led_px_diameter=led_px,
                        unmodulated=False,
                        phase_shift_px=int(round(light.phase_shift_px)),
                        packet_bits=build_packet(light.node_id),
                    )
                )

        # 4. Gaussian readout noise
        if noise_level > 0:
            noise = self._rng.normal(0.0, float(noise_level), canvas.shape).astype(np.float32)
            canvas = canvas + noise

        frame = np.clip(canvas, 0, 255).astype(np.uint8)
        return frame, meta

    def get_world_state(self) -> Dict[str, object]:
        """Export current 3D world positions and velocities for the Top-View 3D display."""
        return {
            "ego_z_m": float(self.ego_z_m),
            "ego_speed_mps": float(self.ego_speed_mps),
            "sim_time_s": float(self.sim_time_s),
            "focal_length_px": float(FOCAL_LENGTH_PX),
            "frame_w": int(FRAME_W),
            "streetlights": [
                {
                    "node_id": int(l.node_id),
                    "x_m": float(l.x_m),
                    "y_m": float(l.y_m),
                    "z_m": float(l.z_m),
                    "phase_shift_px": float(l.phase_shift_px),
                }
                for l in self.streetlights
            ],
            "oncoming_cars": [
                {
                    "x_center_m": float(c.x_center_m),
                    "y_m": float(c.y_m),
                    "z_m": float(c.z_m),
                    "speed_mps": float(c.speed_mps),
                    "track_width_m": float(c.track_width_m),
                }
                for c in self.oncoming_cars
            ],
            "lead_car": {
                "x_center_m": float(self.lead_car.x_center_m),
                "y_m": float(self.lead_car.y_m),
                "z_m": float(self.lead_car.z_m),
                "speed_mps": float(self.lead_car.speed_mps),
                "track_width_m": float(self.lead_car.track_width_m),
            },
        }
