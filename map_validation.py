"""Read-only Beat Saber map/replay event alignment diagnostics.

Supports v2/v3 note arrays and v4 indexed colorNotes/colorNotesData.
This is structural alignment only, not saber collision physics or score validation.
"""
from __future__ import annotations

import bisect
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


def _root_dat_files(zf: zipfile.ZipFile) -> list[str]:
    return [n for n in zf.namelist() if n.lower().endswith(".dat") and "/" not in n.strip("/")]


def _difficulty_file(info: dict[str, Any], difficulty: str, files: list[str]) -> str | None:
    entries: list[dict[str, Any]] = []
    v2_sets = _pick(info, "_difficultyBeatmapSets", "difficultyBeatmapSets", default=[])
    for group in v2_sets if isinstance(v2_sets, list) else []:
        entries.extend(_pick(group, "_difficultyBeatmaps", "difficultyBeatmaps", default=[]) or [])
    v4_entries = _pick(info, "difficultyBeatmaps", default=[])
    if isinstance(v4_entries, list):
        entries.extend(v4_entries)

    matches = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        diff = str(_pick(entry, "_difficulty", "difficulty", default="")).lower()
        filename = _pick(
            entry, "_beatmapFilename", "beatmapFilename",
            "beatmapDataFilename", "beatmapData",
        )
        if diff == difficulty.lower() and isinstance(filename, str) and filename in files:
            matches.append(filename)

    matches = list(dict.fromkeys(matches))
    if len(matches) > 1:
        raise ValueError(
            f"Multiple map files use difficulty {difficulty}; characteristic selection is ambiguous"
        )
    if matches:
        return matches[0]
    return None


def _extract_notes(data: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    version = str(_pick(data, "_version", "version", default=""))
    raw = _pick(data, "_notes", "colorNotes", default=None)
    if not isinstance(raw, list):
        raise ValueError(f"Unsupported or unrecognized beatmap note schema (version {version or 'unknown'})")

    notes: list[dict[str, Any]] = []
    if version.startswith("4"):
        note_data = data.get("colorNotesData")
        if not isinstance(note_data, list):
            raise ValueError("v4 map is missing colorNotesData")
        for timed in raw:
            if not isinstance(timed, dict):
                continue
            beat, index = timed.get("b"), timed.get("i")
            if not isinstance(beat, (int, float)) or not math.isfinite(beat):
                continue
            if not isinstance(index, int) or index < 0 or index >= len(note_data):
                raise ValueError(f"v4 color note data index out of range: {index}")
            metadata = note_data[index]
            if not isinstance(metadata, dict):
                raise ValueError(f"v4 colorNotesData[{index}] must be an object")
            x, y, color = metadata.get("x"), metadata.get("y"), metadata.get("c")
            direction = metadata.get("d", 8)
            if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (x, y, color)):
                continue
            notes.append({
                "beat": float(beat), "x": int(x), "y": int(y),
                "color": int(color), "direction": int(direction),
            })
        return notes, version

    # v2 and v3 both expose note position/color on each timed note object.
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


def _get_bpm_and_changes(info: dict[str, Any], beatmap: dict[str, Any]) -> tuple[float, list[dict[str, Any]]]:
    audio = info.get("audio", {}) if isinstance(info.get("audio"), dict) else {}
    bpm = _pick(info, "_beatsPerMinute", "beatsPerMinute", default=None)
    if bpm is None:
        bpm = audio.get("bpm")
    if bpm is None:
        bpm = _pick(beatmap, "_beatsPerMinute", "beatsPerMinute", default=None)
    if not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or bpm <= 0:
        raise ValueError(
            "Map BPM is missing or uses an external BPM map; variable-BPM v4 audioDataFilename is not yet supported"
        )
    changes = _pick(beatmap, "_BPMChanges", "bpmEvents", default=[]) or []
    if not isinstance(changes, list):
        changes = []
    return float(bpm), changes


def validate_map_replay_alignment(
    map_archive: Path,
    replay_path: Path,
    tolerance_seconds: float = 0.18,
) -> dict[str, Any]:
    if not math.isfinite(tolerance_seconds) or tolerance_seconds <= 0 or tolerance_seconds > 2:
        raise ValueError("tolerance_seconds must be greater than 0 and no more than 2")

    from bsor.Bsor import make_bsor, NOTE_EVENT_GOOD, NOTE_EVENT_BAD, NOTE_EVENT_MISS

    with zipfile.ZipFile(map_archive) as zf:
        names = _root_dat_files(zf)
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
    bpm, changes = _get_bpm_and_changes(info, beatmap)
    buckets: dict[tuple[int, int, int], list[tuple[float, int]]] = {}
    for index, note in enumerate(map_notes):
        key = (note["x"], note["y"], note["color"])
        buckets.setdefault(key, []).append((
            _beat_to_seconds(note["beat"], bpm, changes), index
        ))
    for values in buckets.values():
        values.sort()

    relevant_events = [
        n for n in replay.notes
        if n.event_type in (NOTE_EVENT_GOOD, NOTE_EVENT_BAD, NOTE_EVENT_MISS)
    ]
    # This version matches standard color notes only. Slider and chain scoring
    # types use separate map object arrays and are deliberately excluded.
    events = [n for n in relevant_events if n.scoringType in (0, 3)]
    excluded_special_events = len(relevant_events) - len(events)
    unmatched = []
    matched = 0
    used_indices: set[int] = set()
    for event in events:
        key = (int(event.lineIndex), int(event.noteLineLayer), int(event.colorType))
        values = buckets.get(key, [])
        event_time = float(event.event_time)
        times = [item[0] for item in values]
        pos = bisect.bisect_left(times, event_time)
        choices = [i for i in (pos - 1, pos) if 0 <= i < len(values)]
        best_local = min(choices, key=lambda i: abs(values[i][0] - event_time)) if choices else None
        if best_local is not None:
            nearest_time, original_index = values[best_local]
            delta = abs(nearest_time - event_time)
        else:
            original_index, delta = None, float("inf")

        if original_index is not None and delta <= tolerance_seconds:
            used_indices.add(original_index)
            matched += 1
            values.pop(best_local)
        else:
            unmatched.append({
                "event_time": event_time,
                "lane": key[0], "layer": key[1], "color": key[2],
                "nearest_delta_seconds": None if best_local is None else round(delta, 4),
            })

    return {
        "map_format_version": version,
        "difficulty": difficulty,
        "map_note_count": len(map_notes),
        "replay_note_event_count": len(events),
        "excluded_slider_chain_event_count": excluded_special_events,
        "matched_events": matched,
        "unmatched_replay_events": len(unmatched),
        "map_notes_without_replay_event": max(0, len(map_notes) - matched),
        "match_tolerance_seconds": tolerance_seconds,
        "alignment_status": "aligned" if not unmatched else "partial",
        "gameplay_collision_validation": False,
        "score_validation": False,
        "unmatched_event_examples": unmatched[:20],
        "limitations": [
            "Checks note event time/lane/layer/color only; it does not simulate saber trajectories or collisions.",
            "Slider/chain events are excluded from matching; bombs, walls, cut directions, and score validation are not checked.",
            "Map/replay time origins can differ; treat the result as a diagnostic, not proof of valid gameplay.",
            "Variable-BPM v4 audioDataFilename maps are not supported yet.",
        ],
    }
