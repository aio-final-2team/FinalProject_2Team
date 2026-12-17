"""같은 교사와 자료로 작성 시작부터 반 전체 발송 준비까지 잰다."""

import argparse
import json
from time import monotonic


def measure(first):
    names = {"manual": "직접 작성", "ai": "AI 초안 검토"}
    result = {"first": first}
    for method in sorted(names, key=lambda key: key != first):
        input(f"{names[method]} 자료 읽기 직전에 Enter")
        start = monotonic()
        input("반 전체의 발송 준비가 끝나면 Enter")
        result[method + "_seconds"] = round(monotonic() - start, 3)
    result["saved_seconds"] = round(result["manual_seconds"] - result["ai_seconds"], 3)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", choices=("ai", "manual"))
    print(json.dumps(measure(parser.parse_args().first)))
