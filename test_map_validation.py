import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from bsor.Bsor import Note, NOTE_EVENT_MISS

from map_validation import validate_map_replay_alignment
from test_candidate_engine import _make_seed


class MapValidationTests(unittest.TestCase):
    def test_matches_map_note_to_replay_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            replay_path = root / "seed.bsor"
            map_path = root / "map.zip"
            _make_seed(replay_path)

            from bsor.Bsor import make_bsor
            with replay_path.open("rb") as stream:
                replay = make_bsor(stream)

            event = Note()
            event.note_id = 1108
            event.event_time = 0.5
            event.spawn_time = 0.0
            event.event_type = NOTE_EVENT_MISS
            event.lineIndex = 1
            event.noteLineLayer = 1
            event.colorType = 0
            event.scoringType = 0
            event.cutDirection = 8
            event.cut = None
            event.pre_score = event.post_score = event.acc_score = event.score = 0
            special = Note()
            special.note_id = 41108
            special.event_time = 1.0
            special.spawn_time = 0.0
            special.event_type = NOTE_EVENT_MISS
            special.lineIndex, special.noteLineLayer, special.colorType = 1, 1, 0
            special.scoringType, special.cutDirection, special.cut = 4, 8, None
            special.pre_score = special.post_score = special.acc_score = special.score = 0
            replay.notes = [event, special]
            with replay_path.open("wb") as stream:
                replay.write(stream)

            info = {
                "_version": "2.0.0",
                "_beatsPerMinute": 120,
                "_difficultyBeatmapSets": [{
                    "_difficultyBeatmaps": [{
                        "_difficulty": "Expert",
                        "_beatmapFilename": "Expert.dat",
                    }]
                }],
            }
            beatmap = {
                "_version": "2.2.0",
                "_notes": [{
                    "_time": 1,
                    "_lineIndex": 1,
                    "_lineLayer": 1,
                    "_type": 0,
                    "_cutDirection": 8,
                }],
                "_BPMChanges": [],
            }
            with zipfile.ZipFile(map_path, "w") as zf:
                zf.writestr("Info.dat", json.dumps(info))
                zf.writestr("Expert.dat", json.dumps(beatmap))

            report = validate_map_replay_alignment(map_path, replay_path)
            self.assertEqual(report["matched_events"], 1)
            self.assertEqual(report["excluded_slider_chain_event_count"], 1)
            self.assertEqual(report["alignment_status"], "aligned")
            self.assertFalse(report["gameplay_collision_validation"])
            self.assertFalse(report["score_validation"])

    def test_parses_v4_indexed_color_notes(self):
        from map_validation import _extract_notes
        notes, version = _extract_notes({
            "version": "4.0.0",
            "colorNotes": [{"b": 2.5, "i": 0}],
            "colorNotesData": [{"x": 2, "y": 1, "c": 1, "d": 3}],
        })
        self.assertEqual(version, "4.0.0")
        self.assertEqual(notes[0]["beat"], 2.5)
        self.assertEqual((notes[0]["x"], notes[0]["y"], notes[0]["color"]), (2, 1, 1))

    def test_rejects_invalid_v4_note_data_index(self):
        from map_validation import _extract_notes
        with self.assertRaisesRegex(ValueError, "index out of range"):
            _extract_notes({
                "version": "4.0.0",
                "colorNotes": [{"b": 2.5, "i": 4}],
                "colorNotesData": [],
            })

    def test_full_v4_info_and_beatmap_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            replay_path = root / "seed.bsor"
            map_path = root / "map.zip"
            _make_seed(replay_path)
            from bsor.Bsor import make_bsor
            with replay_path.open("rb") as stream:
                replay = make_bsor(stream)
            event = Note()
            event.note_id = 1108
            event.event_time = 0.5
            event.spawn_time = 0.0
            event.event_type = NOTE_EVENT_MISS
            event.lineIndex, event.noteLineLayer, event.colorType = 1, 1, 0
            event.scoringType, event.cutDirection, event.cut = 0, 8, None
            event.pre_score = event.post_score = event.acc_score = event.score = 0
            replay.notes = [event]
            with replay_path.open("wb") as stream:
                replay.write(stream)

            info = {
                "version": "4.0.0",
                "audio": {"songFilename": "song.ogg", "bpm": 120},
                "difficultyBeatmaps": [{
                    "difficulty": "Expert",
                    "characteristic": "Standard",
                    "beatmapDataFilename": "Expert.dat",
                    "noteJumpMovementSpeed": 10,
                    "noteJumpStartBeatOffset": 0,
                }],
            }
            beatmap = {
                "version": "4.0.0",
                "colorNotes": [{"b": 1, "i": 0}],
                "colorNotesData": [{"x": 1, "y": 1, "c": 0, "d": 8}],
            }
            with zipfile.ZipFile(map_path, "w") as zf:
                zf.writestr("Info.dat", json.dumps(info))
                zf.writestr("Expert.dat", json.dumps(beatmap))
            report = validate_map_replay_alignment(map_path, replay_path)
            self.assertEqual(report["map_format_version"], "4.0.0")
            self.assertEqual(report["matched_events"], 1)
            self.assertEqual(report["alignment_status"], "aligned")


if __name__ == "__main__":
    unittest.main()
