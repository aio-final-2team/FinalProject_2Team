import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("loghub_replay", ROOT / "tools/step4/loghub_replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_five_failures_within_window_trigger():
    lines = [f"Dec 10 10:00:{i:02d} host sshd[1]: Failed password for user from 192.0.2.1"
             for i in range(5)]
    assert replay.detect(lines, 60, 5) == ("장애 후보", 5, 5)


def test_sparse_failures_stay_normal():
    lines = [f"Dec 10 10:{i:02d}:00 host sshd[1]: Failed password for user from 192.0.2.1"
             for i in range(5)]
    assert replay.detect(lines, 60, 5)[0] == "정상"
