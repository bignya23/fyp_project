#!/usr/bin/env python3
"""Generate synthetic OCC rolling-shutter images containing multiple lights."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from transmitter_sim.channel_model import (
    FRAME_H,
    FRAME_W,
    RollingShutterSimulator,
    _add_clutter_blobs,
    _make_background,
)
from transmitter_sim.packet_encoder import build_packet


@dataclass
class LightSpec:
    """Configuration for a single light source inside a multi-light frame."""

    cx: int
    cy: int
    distance_m: float
    node_id: int = 105
    phase_shift_px: int = 0
    unmodulated: bool = False


def parse_light_arg(spec_str: str) -> LightSpec:
    """
    Parse a --light CLI argument.

    Accepted formats:
      node_id:distance_m:cx:cy
      node_id:distance_m:cx:cy:phase_shift_px
      node_id:distance_m:cx:cy:phase_shift_px:unmodulated
    where unmodulated is 0/1 or true/false (or 'headlight'/'occ').
    """
    parts = [p.strip() for p in spec_str.split(":")]
    if len(parts) not in (4, 5, 6):
        raise argparse.ArgumentTypeError(
            f"Invalid --light '{spec_str}'. Expected node_id:distance_m:cx:cy[:phase[:unmodulated]]."
        )

    try:
        node_id = int(parts[0])
        distance_m = float(parts[1])
        cx = int(parts[2])
        cy = int(parts[3])
        phase_shift_px = int(parts[4]) if len(parts) >= 5 else 0
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid numeric value in --light '{spec_str}': {exc}") from exc

    unmodulated = False
    if len(parts) == 6:
        flag = parts[5].lower()
        if flag in {"1", "true", "yes", "headlight", "unmodulated"}:
            unmodulated = True
        elif flag in {"0", "false", "no", "occ"}:
            unmodulated = False
        else:
            raise argparse.ArgumentTypeError(
                f"Invalid unmodulated flag '{parts[5]}' in --light '{spec_str}'."
            )

    validate_light_spec(
        LightSpec(
            cx=cx,
            cy=cy,
            distance_m=distance_m,
            node_id=node_id,
            phase_shift_px=phase_shift_px,
            unmodulated=unmodulated,
        )
    )
    return LightSpec(
        cx=cx,
        cy=cy,
        distance_m=distance_m,
        node_id=node_id,
        phase_shift_px=phase_shift_px,
        unmodulated=unmodulated,
    )


def validate_light_spec(light: LightSpec) -> None:
    """Validate bounds for a LightSpec."""
    if not light.unmodulated and not (0 <= light.node_id <= 255):
        raise ValueError(f"node_id must be in [0, 255], got {light.node_id}")
    if light.distance_m <= 0:
        raise ValueError(f"distance_m must be > 0, got {light.distance_m}")
    if not (0 <= light.cx < FRAME_W):
        raise ValueError(f"cx must be in [0, {FRAME_W - 1}], got {light.cx}")
    if not (0 <= light.cy < FRAME_H):
        raise ValueError(f"cy must be in [0, {FRAME_H - 1}], got {light.cy}")


def load_lights_from_config(config_path: Path) -> list[list[LightSpec]]:
    """
    Load one or more scenes from a JSON config file.

    Supported JSON shapes:
      - {"lights": [ {cx, cy, distance_m, node_id, phase_shift_px, unmodulated}, ... ]}
      - {"scenes": [ {"lights": [...]}, ... ]}
      - [ {cx, cy, ...}, ... ]
    """
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        scenes_raw = [raw]
    elif isinstance(raw, dict) and "scenes" in raw:
        scenes_raw = [s["lights"] for s in raw["scenes"]]
    elif isinstance(raw, dict) and "lights" in raw:
        scenes_raw = [raw["lights"]]
    else:
        raise ValueError(f"Unsupported config format in {config_path}")

    scenes: list[list[LightSpec]] = []
    for scene in scenes_raw:
        lights: list[LightSpec] = []
        for item in scene:
            light = LightSpec(
                cx=int(item["cx"]),
                cy=int(item["cy"]),
                distance_m=float(item["distance_m"]),
                node_id=int(item.get("node_id", 105)),
                phase_shift_px=int(item.get("phase_shift_px", 0)),
                unmodulated=bool(item.get("unmodulated", False)),
            )
            validate_light_spec(light)
            lights.append(light)
        if not lights:
            raise ValueError("Each scene in config must define at least one light.")
        scenes.append(lights)
    return scenes


def generate_random_lights(
    rng: np.random.Generator,
    sim: RollingShutterSimulator,
    num_occ_lights: int,
    num_headlights: int,
    node_ids: Optional[list[int]],
    min_distance: float,
    max_distance: float,
) -> list[LightSpec]:
    """Place multiple non-overlapping OCC and unmodulated lights in a frame."""
    total = num_occ_lights + num_headlights
    if total <= 0:
        raise ValueError("Total number of lights must be at least 1.")

    placed: list[tuple[LightSpec, float]] = []
    roles = [False] * num_occ_lights + [True] * num_headlights
    rng.shuffle(roles)

    occ_idx = 0
    for idx, is_unmodulated in enumerate(roles):
        distance_m = float(np.round(rng.uniform(min_distance, max_distance), 2))
        led_px = sim.get_led_px_diameter(distance_m)
        margin_x = int(max(led_px * 0.8 + 40, 80))
        margin_y = int(max(led_px * 0.8 + 40, 80))
        max_y = min(FRAME_H - margin_y, 960 - margin_y)
        if max_y <= margin_y:
            margin_y = FRAME_H // 4
            max_y = (FRAME_H * 3) // 4

        chosen_xy: Optional[tuple[int, int]] = None
        for _ in range(300):
            cx = int(rng.integers(margin_x, FRAME_W - margin_x))
            cy = int(rng.integers(margin_y, max_y))
            ok = True
            for prev_light, prev_px in placed:
                min_sep = 0.85 * (led_px + prev_px) + 50.0
                if np.hypot(cx - prev_light.cx, cy - prev_light.cy) < min_sep:
                    ok = False
                    break
            if ok:
                chosen_xy = (cx, cy)
                break

        if chosen_xy is None:
            # Fallback to an evenly spaced horizontal slot if dense packing failed
            slot_w = (FRAME_W - 2 * margin_x) / max(total, 1)
            cx = int(margin_x + (idx + 0.5) * slot_w)
            cy = int(rng.integers(margin_y, max_y))
            chosen_xy = (cx, cy)

        if is_unmodulated:
            node_id = 0
            phase_shift_px = 0
        else:
            if node_ids:
                node_id = int(node_ids[occ_idx % len(node_ids)])
            else:
                node_id = int(rng.integers(0, 256))
            occ_idx += 1
            phase_shift_px = int(rng.integers(0, 120))

        light = LightSpec(
            cx=chosen_xy[0],
            cy=chosen_xy[1],
            distance_m=distance_m,
            node_id=node_id,
            phase_shift_px=phase_shift_px,
            unmodulated=is_unmodulated,
        )
        placed.append((light, led_px))

    return [item[0] for item in placed]


def render_multi_light_frame(
    lights: list[LightSpec],
    noise_level: float = 5.0,
    add_clutter: bool = True,
    pixels_per_bit: Optional[float] = None,
    seed: Optional[int] = None,
) -> tuple[np.ndarray, list[dict]]:
    """
    Render one 1920x1080 uint8 BGR image containing all specified lights.

    Returns:
        (frame, lights_metadata)
    """
    rng = np.random.default_rng(seed=seed)
    sim = RollingShutterSimulator(add_clutter=add_clutter, pixels_per_bit=pixels_per_bit)

    canvas = _make_background(rng)
    if add_clutter:
        _add_clutter_blobs(canvas, rng)

    lights_meta: list[dict] = []
    for light in lights:
        validate_light_spec(light)
        sim.cx = light.cx
        sim.cy = light.cy

        led_px_diameter = sim._project_diameter(light.distance_m)
        gaussian_mask = sim._build_gaussian_mask(led_px_diameter)
        if light.unmodulated:
            led_layer = sim._render_unmodulated(led_px_diameter, gaussian_mask)
            packet_bits = "N/A"
        else:
            led_layer = sim._render_ook_stripes(
                node_id=light.node_id,
                led_px_diameter=led_px_diameter,
                gaussian_mask=gaussian_mask,
                phase_shift_px=light.phase_shift_px,
            )
            packet_bits = build_packet(light.node_id)

        canvas = canvas + led_layer
        entry = asdict(light)
        entry["led_px_diameter"] = round(led_px_diameter, 2)
        entry["packet_bits"] = packet_bits
        entry["pixels_per_bit"] = sim.pixels_per_bit
        lights_meta.append(entry)

    if noise_level > 0:
        noise = rng.normal(0.0, float(noise_level), canvas.shape).astype(np.float32)
        canvas = canvas + noise

    frame = np.clip(canvas, 0, 255).astype(np.uint8)
    return frame, lights_meta


def annotate_frame(frame: np.ndarray, lights_meta: list[dict]) -> np.ndarray:
    """Draw bounding boxes and ground-truth labels on a copy of the frame."""
    annotated = frame.copy()
    for idx, meta in enumerate(lights_meta, start=1):
        cx = meta["cx"]
        cy = meta["cy"]
        r = int(np.ceil(meta["led_px_diameter"] / 2.0))
        color = (0, 180, 255) if meta["unmodulated"] else (0, 255, 0)
        cv2.rectangle(
            annotated,
            (max(cx - r, 0), max(cy - r, 0)),
            (min(cx + r, FRAME_W - 1), min(cy + r, FRAME_H - 1)),
            color,
            2,
        )
        label = (
            f"L{idx} HEADLIGHT {meta['distance_m']}m"
            if meta["unmodulated"]
            else f"L{idx} ID={meta['node_id']} {meta['distance_m']}m"
        )
        cv2.putText(
            annotated,
            label,
            (max(cx - r, 10), max(cy - r - 10, 24)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )
    return annotated


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate synthetic OCC rolling-shutter images with multiple lights."
    )
    parser.add_argument(
        "--num-images",
        type=int,
        default=5,
        help="Number of images to generate (default: 5). Ignored if --config defines multiple scenes.",
    )
    parser.add_argument(
        "--num-lights",
        type=int,
        default=3,
        help="Number of modulated OCC lights per random image (default: 3).",
    )
    parser.add_argument(
        "--num-headlights",
        type=int,
        default=1,
        help="Number of unmodulated decoy headlights per random image (default: 1).",
    )
    parser.add_argument(
        "--light",
        action="append",
        type=parse_light_arg,
        default=[],
        help="Explicit light spec 'node_id:distance_m:cx:cy[:phase[:unmodulated]]'. Repeatable.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Optional JSON file defining explicit light scenes.",
    )
    parser.add_argument(
        "--node-ids",
        type=str,
        default="",
        help="Optional comma-separated node IDs to assign in random mode (e.g. '100,105,208').",
    )
    parser.add_argument("--min-distance", type=float, default=2.5, help="Min random light distance in meters.")
    parser.add_argument("--max-distance", type=float, default=4.5, help="Max random light distance in meters.")
    parser.add_argument("--noise", "--noise-level", dest="noise_level", type=float, default=5.0)
    parser.add_argument("--pixels-per-bit", type=float, default=None, help="Optional override for rows per bit.")
    parser.add_argument("--seed", type=int, default=42, help="Base RNG seed (incremented per image).")
    parser.add_argument("--no-clutter", action="store_true", help="Disable background clutter blobs.")
    parser.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        default=REPO_ROOT / "output" / "multi_light",
        help="Directory where images and ground_truth.json are written.",
    )
    parser.add_argument("--prefix", type=str, default="multi_light", help="Output filename prefix.")
    parser.add_argument(
        "--save-annotated",
        action="store_true",
        help="Also write annotated preview images with bounding boxes and labels.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.num_images < 1:
        raise SystemExit("--num-images must be >= 1")
    if args.min_distance <= 0 or args.max_distance < args.min_distance:
        raise SystemExit("Invalid distance range: ensure 0 < --min-distance <= --max-distance")

    node_ids: Optional[list[int]] = None
    if args.node_ids.strip():
        node_ids = [int(tok.strip()) for tok in args.node_ids.split(",") if tok.strip()]
        for nid in node_ids:
            if not (0 <= nid <= 255):
                raise SystemExit(f"Node ID in --node-ids out of range [0, 255]: {nid}")

    if args.config is not None and args.light:
        raise SystemExit("Use either --config or --light, not both.")

    if args.config is not None:
        scenes = load_lights_from_config(args.config)
    elif args.light:
        scenes = [args.light for _ in range(args.num_images)]
    else:
        scenes = []

    args.output_dir.mkdir(parents=True, exist_ok=True)
    sim_helper = RollingShutterSimulator(
        add_clutter=not args.no_clutter,
        pixels_per_bit=args.pixels_per_bit,
    )

    manifest_frames: list[dict] = []
    total_images = len(scenes) if args.config is not None else args.num_images

    for idx in range(total_images):
        image_seed = args.seed + idx
        if scenes:
            lights = scenes[idx]
        else:
            scene_rng = np.random.default_rng(seed=image_seed)
            lights = generate_random_lights(
                rng=scene_rng,
                sim=sim_helper,
                num_occ_lights=args.num_lights,
                num_headlights=args.num_headlights,
                node_ids=node_ids,
                min_distance=args.min_distance,
                max_distance=args.max_distance,
            )

        frame, lights_meta = render_multi_light_frame(
            lights=lights,
            noise_level=args.noise_level,
            add_clutter=not args.no_clutter,
            pixels_per_bit=args.pixels_per_bit,
            seed=image_seed,
        )

        filename = f"{args.prefix}_{idx + 1:03d}.png"
        out_path = args.output_dir / filename
        if not cv2.imwrite(str(out_path), frame):
            raise SystemExit(f"Failed to write image: {out_path}")

        if args.save_annotated:
            annotated = annotate_frame(frame, lights_meta)
            ann_path = args.output_dir / f"{args.prefix}_{idx + 1:03d}_annotated.png"
            cv2.imwrite(str(ann_path), annotated)

        manifest_frames.append(
            {
                "filename": filename,
                "seed": image_seed,
                "noise_level_sigma": args.noise_level,
                "num_lights": len(lights_meta),
                "lights": lights_meta,
            }
        )

        occ_ids = [m["node_id"] for m in lights_meta if not m["unmodulated"]]
        headlights = sum(1 for m in lights_meta if m["unmodulated"])
        print(
            f"[{idx + 1}/{total_images}] Saved {out_path} | "
            f"OCC nodes={occ_ids} | headlights={headlights} | seed={image_seed}"
        )

    manifest_path = args.output_dir / "ground_truth.json"
    manifest_path.write_text(
        json.dumps({"frames": manifest_frames}, indent=2),
        encoding="utf-8",
    )
    print(f"Saved ground-truth manifest: {manifest_path}")


if __name__ == "__main__":
    main()
