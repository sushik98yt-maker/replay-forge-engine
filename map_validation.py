"""Read-only Beat Saber map/replay alignment checks.

This is structural validation, not a gameplay physics simulator. It verifies
that replay note events can be matched to mapped note objects by time, lane,
layer and color. It does not prove saber collision geometry or recompute score.
"""
from __future__ import annotations

import json
import math
import zipfile
from pathlib import Path
from typing import Any


def _read_json(zf: zipfile.ZipFile, name: str) -> dict[str, Any]:
    try:
        value = json.loads(zf.read(name))
    except (KeyError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read valid JSON file {name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{name} must contain a JSON object")
    return value


def _pick(d: dict[str, Any], *keys: str, default=None):
    for key in keys:
        if key in d:
            return d[key]
    return default


def _map_files(zf: zipfile.ZipFile) -> list[str]:
    return [n for n in zf.namelist() if n.lower().endswith(".dat") and "/" not in n.strip("/")]


def _difficulty_file(info: dict[str, Any], replay_difficulty: str, files: list[str]) -> str | None:
    sets = _pick(info, "_difficultyBeatmapSets", "difficultyBeatmapSets", default=[])
    for group in sets if isinstance(sets, list) else []:
        for entry in _pick(group, "_difficultyBeatmaps", "difficultyBeatmaps", default=[]) or []:
            diff = str(_pick(entry, "_difficulty", "difficulty", default="")).lower()
            if diff == replay_difficulty.lower():
                filename = _pick(entry, "_beatmapFilename", "beatmapFilename", "beatmapData")
                if isinstance(filename, str) and filename in files:
                    return filename

    # v4 may store data through indexed tables. Do not guess a file by difficulty
    # unless the Info.dat explicitly names it.
    for name in files:
        if name.lower() == f"{replay_difficulty.lower()}.dat":
            return name
    return None


def _extract_notes(data: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    version = str(_pick(data, "_version", "version", default=""))
    raw = _pick(data, "_notes", "colorNotes", default=None)
    if raw is None:
        # v4 indexed object/table representation is intentionally not guessed.
        raise ValueError(
            f"Unsupported or unrecognized beatmap note schema (version {version or 'unknown'}). "
            "This validator currently parses v2/v3 note arrays only."
        )
    if not isinstance(raw, list):
        raise ValueError("Beatmap notes field must be an array")

    notes = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        beat = _pick(item, "_time", "b")
        x = _pick(item, "_lineIndex", "x")
        y = _pick(item, "_lineLayer", "y")
        color = _pick(item, "_type", "c")
        direction = _pick(item, "_cutDirection", "d", default=8)
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (beat, x, y, color)):
            notes.append({
                "beat": float(beat), "x": int(x), "y": int(y),
                "color": int(color), "direction": int(direction),
            })
    return notes, version


def _beat_to_seconds(beat: float, bpm: float, changes: list[dict[str, Any]]) -> float:
    valid = sorted(
        (float(_pick(c, "_time", "b")), float(_pick(c, "_BPM", "m")))
        for c in changes
        if isinstance(c, dict)
        and isinstance(_pick(c, "_time", "b"), (int, float))
        and isinstance(_pick(c, "_BPM", "m"), (int, float))
        and float(_pick(c, "_BPM", "m")) > 0
    )
    seconds = 0.0
    current_beat = 0.0
    current_bpm = bpm
    for change_beat, next_bpm in valid:
        if change_beat >= beat:
            break
        if change_beat > current_beat:
            seconds += (change_beat - current_beat) * 60.0 / current_bpm
        current_beat = max(current_beat, change_beat)
        current_bpm = next_bpm
    seconds += max(0.0, beat - current_beat) * 60.0 / current_bpm
    return seconds


def validate_map_replay_alignment(
    map_archive: Path,
    replay_path: Path,
    tolerance_seconds: float = 0.18,
) -> dict[str, Any]:
    from bsor.Bsor import make_bsor, NOTE_EVENT_GOOD, NOTE_EVENT_BAD, NOTE_EVENT_MISS

    with zipfile.ZipFile(map_archive) as zf:
        names = _map_files(zf)
        info_name = next((n for n in names if n.lower() == "info.dat"), None)
        if not info_name:
            raise ValueError("Map archive has no root Info.dat")
        info = _read_json(zf, info_name)
        with replay_path.open("rb") as stream:
            replay = make_bsor(stream)
        difficulty = str(getattr(replay.info, "difficulty", ""))
        map_name = _difficulty_file(info, difficulty, names)
        if not map_name:
            raise ValueError(f"Could not locate the {difficulty or 'replay'} difficulty file in Info.dat")
        beatmap = _read_json(zf, map_name)

    map_notes, version = _extract_notes(beatmap)
    bpm = _pick(info, "_beatsPerMinute", "beatsPerMinute", default=None)
    if not isinstance(bpm, (int, float)) or bpm <= 0:
        bpm = _pick(beatmap, "_beatsPerMinute", "beatsPerMinute", default=None)
    if not isinstance(bpm, (int, float)) or bpm <= 0:
        raise ValueError("Map BPM is missing or invalid")

    changes = _pick(beatmap, "_BPMChanges", "bpmEvents", default=[]) or []
    timed_map_notes = []
    for note in map_notes:
        timed_map_notes.append({
            **note,
            "seconds": _beat_to_seconds(note["beat"], float(bpm), changes),
        })

    events = [
        n for n in replay.notes
        if n.event_type in (NOTE_EVENT_GOOD, NOTE_EVENT_BAD, NOTE_EVENT_MISS)
    ]
    unmatched = []
    matched = 0
    used: set[int] = set()
    for event in events:
        best_idx = None
        best_delta = float("inf")
        for idx, note in enumerate(timed_map_notes):
            if idx in used:
                continue
            if note["color"] != int(event.colorType):
                continue
            if note["x"] != int(event.lineIndex) or note["y"] != int(event.noteLineLayer):
                continue
            delta = abs(note["seconds"] - float(event.event_time))
            if delta < best_delta:
                best_delta, best_idx = delta, idx
        if best_idx is not None and best_delta <= tolerance_seconds:
            used.add(best_idx)
            matched += 1
        else:
            unmatched.append({
                "event_time": float(event.event_time),
                "lane": int(event.lineIndex),
                "layer": int(event.noteLineLayer),
                "color": int(event.colorType),
                "nearest_delta_seconds": None if best_idx is None else round(best_delta, 4),
            })

    return {
        "map_format_version": version,
        "difficulty": difficulty,
        "map_note_count": len(map_notes),
        "replay_note_event_count": len(events),
        "matched_events": matched,
        "unmatched_replay_events": len(unmatched),
        "map_notes_without_replay_event": max(0, len(map_notes) - matched),
        "match_tolerance_seconds": tolerance_seconds,
        "alignment_status": "aligned" if not unmatched else "partial",
        "gameplay_collision_validation": False,
        "score_validation": False,
        "unmatched_event_examples": unmatched[:20],
        "limitations": [
            "This checks time/lane/layer/color alignment only.",
            "It does not simulate saber trajectories, cut directions, collisions, bombs, walls, or misses.",
            "Replay and map time origins may differ on some maps; treat this as a diagnostic.",
            "v4 indexed note tables are not supported by this parser yet.",
        ],
    }
