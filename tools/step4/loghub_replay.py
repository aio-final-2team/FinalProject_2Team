"""Loghub OpenSSH 고정 줄 범위를 재생해 인증 실패 급증을 감지한다."""

import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "tools/step4/loghub_samples.json"
OUTPUT = ROOT / "Docs/Step4/T58_실행증거/LOGHUB/replay.json"
STAMP = re.compile(r"^([A-Z][a-z]{2}\s+\d+\s+\d\d:\d\d:\d\d)\s")


def detect(lines, seconds, threshold):
    """표본 안에서 실패 로그가 어느 60초 창에 K개 모이는지 계산한다."""
    failures = []
    for line in lines:
        if "Failed password" not in line:
            continue
        match = STAMP.match(line)
        if not match:
            raise ValueError("인증 실패 로그의 시각을 읽지 못했어요")
        failures.append(datetime.strptime("2026 " + match.group(1), "%Y %b %d %H:%M:%S"))
    failures.sort()
    left = peak = 0
    for right, timestamp in enumerate(failures):
        while timestamp - failures[left] > timedelta(seconds=seconds):
            left += 1
        peak = max(peak, right - left + 1)
    return "장애 후보" if peak >= threshold else "정상", peak, len(failures)


def replay(source, config):
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines()
    result = []
    for sample in config["samples"]:
        start, end = sample["start"], sample["end"]
        if start < 1 or end > len(lines) or start > end:
            raise ValueError(f"표본 범위가 잘못됐어요: {sample['ID']}")
        verdict, peak, total = detect(lines[start - 1:end], config["window_seconds"], config["threshold"])
        result.append({"ID": sample["ID"], "lines": f"{start}-{end}", "signal": sample["signal"],
                       "expected": sample["expected"], "actual": verdict, "failure_events": total,
                       "peak_in_window": peak, "match": verdict == sample["expected"]})
    return {"source_commit": config["source_commit"], "signal": config["signal"],
            "window_seconds": config["window_seconds"], "threshold": config["threshold"],
            "samples": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True, help="저장소 밖 OpenSSH_2k.log")
    parser.add_argument("--config", type=Path, default=SAMPLES)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    result = replay(args.log, config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
