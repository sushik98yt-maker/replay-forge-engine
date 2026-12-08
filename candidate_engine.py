"""Experimental BSOR motion variation generator.

This creates viewable motion variants from an existing replay. It deliberately
preserves the seed's note-event records and score metadata. Therefore variants
are NOT independently validated gameplay and must never be ranked/submitted as
new scores. A collision-aware simulator is a separate required component.
"""
from __future__ import annotations

import copy
import math
import random
from io import BytesIO
from pathlib import Path
from typing import Any

from bsor.Bsor import make_bsor


def _gaussian(t: float, center: float, width: float) -> float:
    z = (t - center) / max(width, 1e-4)
    return math.exp(-0.5 * z * z)


def _rotate_quaternion(obj: Any, rx: float, ry: float, rz: float) -> None:
    """Apply a small axis-angle delta and normalize the resulting quaternion."""
    angle = math.sqrt(rx * rx + ry * ry + rz * rz)
    if angle < 1e-9:
        return
    s = math.sin(angle / 2.0) / angle
    dx, dy, dz, dw = rx * s, ry * s, rz * s, math.cos(angle / 2.0)

    # Hamilton product: existing orientation * local delta.
    x, y, z, w = obj.x_rot, obj.y_rot, obj.z_rot, obj.w_rot
    nx = w * dx + x * dw + y * dz - z * dy
    ny = w * dy - x * dz + y * dw + z * dx
    nz = w * dz + x * dy - y * dx + z * dw
    nw = w * dw - x * dx - y * dy - z * dz
    norm = math.sqrt(nx * nx + ny * ny + nz * nz + nw * nw)
    if norm > 1e-9:
        obj.x_rot, obj.y_rot, obj.z_rot, obj.w_rot = (
            nx / norm, ny / norm, nz / norm, nw / norm
        )


def _make_pulses(rng: random.Random, start: float, end: float, count: int):
    span = max(0.0, end - start)
    pulses = []
    for _ in range(count):
        pulses.append({
            "center": start + rng.random() * span,
            "width": rng.uniform(0.12, 0.48),
            "offset": [rng.uniform(-0.015, 0.015) for _ in range(3)],
            "rotation": [math.radians(rng.uniform(-2.0, 2.0)) for _ in range(3)],
        })
    return pulses


def _apply_hand_variation(hand: Any, t: float, pulses: list[dict]) -> None:
    dx = dy = dz = rx = ry = rz = 0.0
    for pulse in pulses:
        weight = _gaussian(t, pulse["center"], pulse["width"])
        dx += pulse["offset"][0] * weight
        dy += pulse["offset"][1] * weight
        dz += pulse["offset"][2] * weight
        rx += pulse["rotation"][0] * weight
        ry += pulse["rotation"][1] * weight
        rz += pulse["rotation"][2] * weight

    # Bound the combined offset even when several pulse envelopes overlap.
    distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    if distance > 0.06:
        scale = 0.06 / distance
        dx, dy, dz = dx * scale, dy * scale, dz * scale
    rotation = math.sqrt(rx * rx + ry * ry + rz * rz)
    if rotation > math.radians(5):
        scale = math.radians(5) / rotation
        rx, ry, rz = rx * scale, ry * scale, rz * scale

    hand.x += dx
    hand.y += dy
    hand.z += dz
    _rotate_quaternion(hand, rx, ry, rz)


def generate_motion_variants(
    seed_replay: Path,
    output_dir: Path,
    count: int = 256,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """Write deterministic, smoothly perturbed BSOR variants; no scores assigned."""
    if count < 1 or count > 5000:
        raise ValueError("count must be between 1 and 5000")

    output_dir.mkdir(parents=True, exist_ok=True)
    with seed_replay.open("rb") as stream:
        original = make_bsor(stream)

    if not original.frames:
        raise ValueError("Seed replay contains no frames")

    start = float(original.frames[0].time)
    end = float(original.frames[-1].time)
    rng = random.Random(seed)
    results: list[dict[str, Any]] = []

    for index in range(count):
        candidate = copy.deepcopy(original)
        if index > 0:
            left_pulses = _make_pulses(rng, start, end, rng.randint(2, 5))
            right_pulses = _make_pulses(rng, start, end, rng.randint(3, 8))
            # Keep motion changes modest and smooth; head and note events remain
            # untouched. These are visualization candidates, not validated hits.
            for frame in candidate.frames:
                t = float(frame.time)
                _apply_hand_variation(frame.left_hand, t, left_pulses)
                _apply_hand_variation(frame.right_hand, t, right_pulses)

        destination = output_dir / f"candidate-{index:04d}.bsor"
        buffer = BytesIO()
        candidate.write(buffer)
        payload = buffer.getvalue()
        if not payload:
            raise RuntimeError(f"Candidate {index} encoded to an empty file")
        destination.write_bytes(payload)

        # Parse each output again to catch malformed BSOR serialization.
        with destination.open("rb") as check_stream:
            check = make_bsor(check_stream)
        if len(check.frames) != len(original.frames) or len(check.notes) != len(original.notes):
            destination.unlink(missing_ok=True)
            raise RuntimeError(f"Candidate {index} failed BSOR round-trip validation")

        results.append({
            "id": index,
            "filename": destination.name,
            "bytes": len(payload),
            "frames": len(check.frames),
            "note_events": len(check.notes),
            "score": None,
            "scoring_status": "unscored",
            "is_seed_copy": index == 0,
        })

    return results
