"""[TEST] 서버 교체 전/후 측정에서 숫자를 꺼내 문서의 빈칸을 채워요. 저장소 루트에서 실행해요.

  python Docs/Step4/T55_실행증거/자원/server_c7i/compare.py import <측정 폴더> [new-p2=new-p2b]   # runs/로 옮기기
  python Docs/Step4/T55_실행증거/자원/server_c7i/compare.py fill                                   # 빈칸 채우기
  python Docs/Step4/T55_실행증거/자원/server_c7i/compare.py check                                  # 남은 빈칸 보기

빈칸 모양: 네모 두 개 사이에 `이름:항목`. 값은 쓸 수 있는 세트의 중앙값이고, `최고:`·`최저:`를 앞에 붙이면 세트 중 가장 큰·작은 값이에요.
`첫:`은 첫 회 값만 써요.
`배:A/B:항목`은 중앙값끼리, `첫배:A/B:항목`은 첫 회끼리 A÷B예요. `차:A/B:항목`은 A가 B보다 몇 % 크거나 작은지, `시간당:이름`은 120장 걸린 시간에서 계산한 한 시간 처리량이에요. `글:`로 시작하는 칸은 사람이 써요. 잰 값이 없으면 채우지 않고 그대로 둬요.
"""
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
LABELS = ("old", "new-same", "new-p1", "new-p2", "new-p3", "new-p4", "new-final", "new-mixed", "new-big",
          # 밤에 4장과 6·8·12·16장을 비교한 것. -r은 사진만, -mixed는 사진과 문의, -all은 다 겹친 부하, -cold는 worker를 막 다시 켠 첫 회예요.
          "new-p4-re", "new-p8", "new-p12", "new-p16", "new-p4-re-r", "new-p8-r", "new-p4-re-mixed", "new-p8-mixed", "new-p4-re-big", "new-p8-big",
          "new-p4-re2-r", "new-p6-r", "new-p4-re2-mixed", "new-p6-mixed", "new-p4-re2-mixed-cold", "new-p6-mixed-cold",
          "new-p4-re2-big", "new-p6-big", "new-p4-re2-asks", "new-p4-all", "new-p6-all", "new-p4-all-cold", "new-p6-all-cold")
BOX = "\u2b1c"
BLANK = re.compile(f"{BOX}([^{BOX}\\n]+){BOX}")


def usable(run):
    """쓸 수 있는 (세트 번호, 단계 이름, 값)과 뺀 이유. 조용히 빼지 않고 이유를 함께 돌려줘요."""
    if run.get("commit_end") != run["info"]["commit"]:
        return [], ["재는 동안 배포 판이 바뀌어 전체를 뺐어요"]
    rows, dropped = [], []
    for row in run["rounds"]:
        if not row.get("finished"):
            dropped.append(f"{row['n']}세트: 도중에 끊김")
        elif row.get("others"):
            dropped.append(f"{row['n']}세트: 같은 시간에 다른 원에서 {row['others']}건을 씀")
        else:
            for step, value in row["steps"].items():
                if "error" in value or value.get("failed") or value.get("draft_failed"):
                    dropped.append(f"{row['n']}세트 {step}: 실패가 있음")
                else:
                    rows.append((row["n"], step, value))
    return rows, dropped


def slim(value):
    """양이 많은 원출력(raw·logs)은 겹친 단계 안에서도 빼요."""
    if isinstance(value, dict):
        return {key: slim(item) for key, item in value.items() if key not in ("raw", "logs")}
    return value


def first(values):
    """중앙값과 섞이지 않게 첫 회 값만 골라요."""
    return values[0]


def dig(value, path):
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def number(value):
    # 26.95가 26.9로 내려가지 않게 0.5는 올려요.
    return f"{int(value + 0.5)}" if value >= 100 or value == int(value) else f"{int(value * 10 + 0.5) / 10:.1f}"


def measure(runs, label, item, pick=median):
    run = runs.get(label)
    if not run:
        return None
    if item == "세트":
        return len({n for n, *_ in usable(run)[0]}) or None
    if item == "뺀 세트":
        return " / ".join(usable(run)[1]) or "없음"
    if item == "판":
        return run["info"]["commit"][:8]
    if item == "날짜":
        return run["started"][:16].replace("T", " ")
    if item.startswith("설정."):  # 설정.worker-media.cpus, 설정.worker.concurrency, 설정.api.DB_POOL_SIZE
        _, box, key = item.split(".")
        config = run["server"]["config"][box]
        if key == "concurrency":
            return config[key][0].split("=")[1] if config[key] else None
        return config[key] if key in config else config["env"].get(key, "비움")
    step, *path = item.split(".")
    if path[0] in ("cpu", "mem"):  # photos120.mem.worker-media, photos120.cpu.서버, 모두.mem.api
        path = ["load", "host_cpu_pct", "mean"] if path[1] == "서버" else ["load", "box", path[1], {"cpu": "cpu_pct_mean", "mem": "mem_MiB_max"}[path[0]]]
    values = [v for n, name, row in usable(run)[0]
              if step in (name, "모두") and (pick is not first or n == 1) and (v := dig(row, path)) is not None]
    return pick(values) if values else None


def answer(runs, key):
    if key.startswith("글:"):
        return None
    if key.startswith(("배:", "첫배:")):
        kind, pair, item = key.split(":")
        a, b = (measure(runs, label, item, first if kind == "첫배" else median) for label in pair.split("/"))
        return f"{a / b:.1f}" if a and b else None
    if key.startswith("차:"):
        _, pair, item = key.split(":")
        a, b = (measure(runs, label, item) for label in pair.split("/"))
        return f"{(a / b - 1) * 100:+.1f}%" if a and b else None
    if key.startswith("시간당:"):
        seconds = measure(runs, key.split(":")[1], "photos120.done_s")
        return f"{round(120 / seconds * 3600, -1):,.0f}" if seconds else None
    name, _, rest = key.partition(":")
    pick = {"최고": max, "최저": min, "첫": first}.get(name, median)
    value = measure(runs, *(rest if pick is not median else key).split(":"), pick)
    return number(value) if isinstance(value, (int, float)) else value


def main(command, *args):
    if command == "import":
        folder, renames = Path(args[0]), dict(a.split("=") for a in args[1:])
        for label in LABELS:
            source = folder / f"{renames.get(label, label)}.json"
            # 다른 설정과 번갈아 재느라 회차마다 파일이 따로면 한 측정으로 묶어요.
            parts = [source] if source.exists() else sorted(folder.glob(f"{source.stem}-[0-9].json"))
            if parts:
                run, *others = (json.loads(part.read_text()) for part in parts)
                for other in others:
                    if other["info"]["commit"] != run["info"]["commit"] or other.get("commit_end") != run.get("commit_end"):
                        raise SystemExit(f"[TEST] {label}: 회차마다 배포 판이 달라 묶을 수 없어요")
                    run["rounds"] += other["rounds"]
                if others:
                    run["rounds"] = [row | {"n": number} for number, row in enumerate(run["rounds"], 1)]
                run.pop("samples", None)  # 1초 간격 원본은 커서 요약(load)만 남겨요
                run["info"].pop("qa_orgs", None)
                for row in run["rounds"]:
                    row["steps"] = slim(row["steps"])
                (RUNS / f"{label}.json").write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n")
                print("[TEST] 옮김", *(part.name for part in parts), "→", label)
        return 0
    runs = {label: json.loads((RUNS / f"{label}.json").read_text()) for label in LABELS if (RUNS / f"{label}.json").exists()}
    names = subprocess.run(["git", "ls-files", "-coz", "--exclude-standard"], capture_output=True, text=True).stdout.split("\0")
    left = 0
    for path in map(Path, sorted(set(names) - {""})):
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:  # 사진·PDF 같은 파일
            continue
        if command == "fill":
            filled = BLANK.sub(lambda m: m[0] if (v := answer(runs, m[1])) is None else str(v), text)
            if filled != text:  # 빈칸이 없는 파일은 줄바꿈도 건드리지 않아요.
                path.write_text(filled)
            text = filled
        for line, content in enumerate(text.splitlines(), 1):
            for key in BLANK.findall(content):
                left += 1
                print(f"[TEST] {path}:{line} {key}")
    print(f"[TEST] 측정 {len(runs)}개 · 남은 빈칸 {left}개")
    return left > 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
