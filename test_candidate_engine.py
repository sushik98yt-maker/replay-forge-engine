import math
import tempfile
import unittest
from pathlib import Path

from bsor.Bsor import Bsor, Frame, Info, VRObject, make_bsor

from candidate_engine import generate_motion_variants


def _vr_object(x=0.0, y=1.0, z=0.0):
    obj = VRObject()
    obj.x, obj.y, obj.z = x, y, z
    obj.x_rot = obj.y_rot = obj.z_rot = 0.0
    obj.w_rot = 1.0
    return obj


def _make_seed(path: Path):
    replay = Bsor()
    replay.magic_number = 0x442D3D69
    replay.file_version = 1

    info = Info()
    info.version = "1.0"
    info.gameVersion = "1.0"
    info.timestamp = "2026-01-01T00:00:00Z"
    info.playerId = "test"
    info.playerName = "Replay Forge test"
    info.platform = "test"
    info.trackingSystem = "test"
    info.hmd = "test"
    info.controller = "test"
    info.songHash = "0" * 40
    info.songName = "Test"
    info.mapper = "Test"
    info.difficulty = "Expert"
    info.score = 0
    info.mode = "Standard"
    info.environment = "DefaultEnvironment"
    info.modifiers = ""
    info.jumpDistance = 12.0
    info.leftHanded = False
    info.height = 1.7
    info.startTime = 0.0
    info.failTime = 0.0
    info.speed = 1.0
    replay.info = info

    replay.frames = []
    for i in range(120):
        t = i / 60.0
        replay.frames.append(Frame())
        replay.frames[-1].time = t
        replay.frames[-1].fps = 60
        replay.frames[-1].head = _vr_object(0, 1.6, 0)
        replay.frames[-1].left_hand = _vr_object(-0.25, 1.1, 0.3)
        replay.frames[-1].right_hand = _vr_object(0.25, 1.1, 0.3)

    replay.notes = []
    replay.walls = []
    replay.heights = []
    replay.pauses = []
    replay.controller_offsets = []
    replay.user_data = []

    with path.open("wb") as stream:
        replay.write(stream)


class CandidateEngineTests(unittest.TestCase):
    def test_generates_round_trip_bsor_variants(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seed.bsor"
            output = root / "candidates"
            _make_seed(seed)

            candidates = generate_motion_variants(seed, output, count=4, seed=1234)

            self.assertEqual(len(candidates), 4)
            self.assertTrue(candidates[0]["is_seed_copy"])
            self.assertIsNone(candidates[0]["score"])
            self.assertEqual(candidates[1]["scoring_status"], "unscored")

            with (output / "candidate-0000.bsor").open("rb") as stream:
                baseline = make_bsor(stream)
            with (output / "candidate-0001.bsor").open("rb") as stream:
                changed = make_bsor(stream)

            self.assertEqual(len(baseline.frames), len(changed.frames))
            self.assertEqual(len(baseline.notes), len(changed.notes))
            self.assertTrue(any(
                abs(a.left_hand.x - b.left_hand.x) > 1e-7
                or abs(a.right_hand.y - b.right_hand.y) > 1e-7
                for a, b in zip(baseline.frames, changed.frames)
            ))
            for original_frame, candidate_frame in zip(baseline.frames, changed.frames):
                for original_hand, candidate_hand in (
                    (original_frame.left_hand, candidate_frame.left_hand),
                    (original_frame.right_hand, candidate_frame.right_hand),
                ):
                    offset = math.dist(
                        (original_hand.x, original_hand.y, original_hand.z),
                        (candidate_hand.x, candidate_hand.y, candidate_hand.z),
                    )
                    self.assertLessEqual(offset, 0.06001)
                    q_norm = math.sqrt(
                        candidate_hand.x_rot ** 2 + candidate_hand.y_rot ** 2
                        + candidate_hand.z_rot ** 2 + candidate_hand.w_rot ** 2
                    )
                    self.assertAlmostEqual(q_norm, 1.0, places=5)

    def test_rejects_out_of_range_trial_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            seed = root / "seed.bsor"
            _make_seed(seed)
            with self.assertRaises(ValueError):
                generate_motion_variants(seed, root / "out", count=0)


if __name__ == "__main__":
    unittest.main()
