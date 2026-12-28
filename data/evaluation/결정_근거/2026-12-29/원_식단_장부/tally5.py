"""[TEST] 알레르기 재기 결과를 PASS_r5의 선마다 센다. AI를 부르지 않는다. 앱 코드가 있는 최상위에서 실행한다."""

from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from weeks5 import CLASS, asks, public_weeks  # noqa: E402

NEVER = ("r5-07", "r5-13", "r5-14", "r5-15", "r5-16")


def load(folder, names):
    return [o for n in names for o in json.loads((folder / (n+".json")).read_text())["observations"]]


def spread(numbers):
    return dict(mean=round(mean(numbers), 2), most=max(numbers))


def sets(week):
    return {k: set(week[k]) for k in ("numbered", "bare")}


def main(out, old):
    key = json.loads((HERE / "r5/link_key.json").read_text())
    runs = sorted(p.stem for p in out.glob("*.json") if p.stem not in ("r5_old", "weeks"))
    new = [o for o in load(out, runs) if o["version"] == "new"]
    before = [o for o in load(old, ("main_allergy", "recheck3", "legend3")) if o["version"] == "old"]
    before += load(out, ("r5_old",))
    rounds = sorted({o["repeat"] for o in new})
    total = {name: Counter() for name in ("old", "new")}
    groups = defaultdict(Counter)
    for version, rows in (("old", before), ("new", new)):
        for o in rows:
            seen = {k: v for k, v in o["metrics"].items() if v}
            total[version].update(seen)
            groups[version, o["group"]].update(seen, observations=1)
    failed = [(o["id"], o["repeat"], f["site"], f["word"], f["reason"]) for o in new for f in o["stats"]["failed"]]
    marks, extra, beyond, links = Counter(), Counter(), Counter(), defaultdict(list)
    for o in new:
        for item, (names, more, words) in o["output"]["linked"].items():
            links[o["repeat"], item].append((tuple(names), more, tuple(words)))
            if item in key:
                gold = key[item]
                marks[item] += bool(set(gold["names"]) - set(names))
                extra[item] += bool(set(names) - set(gold["names"]))
                beyond[item] += gold["beyond"] is not None and more != gold["beyond"]
    weeks = list(public_weeks().values())
    memo, per_round, reasons = {}, {}, defaultdict(set)
    for r in rounds:
        sums = defaultdict(float)
        for item in CLASS:
            calls = links.get((r, item)) or [((), True, ())]
            for link in calls:  # 한 회에 같은 품목을 여러 번 이었으면 고르게 나눈다
                if (item, link) not in memo:
                    memo[item, link] = [asks(meals, item, link) for meals in weeks]
                got = memo[item, link]
                for i, kind in enumerate(("numbered", "bare")):
                    sums[item, kind] += mean(len(w[i]) for w in got) / len(calls)
                for w in got:
                    for name in w[0]:
                        word = next((x for x in (item, *link[0], *link[2]) if x in "".join(name.split())), "번호로 알 수 없는 품목")
                        reasons[item, word].add(name)
        per_round[r] = {kind: {item: round(sums[item, kind], 2) for item in CLASS} for kind in ("numbered", "bare")}
    known = [sum(n for i, n in v["numbered"].items() if not key[i]["beyond"]) for v in per_round.values()]
    nuts = [w for w in json.loads((out / "weeks.json").read_text())["weeks"]] if (out / "weeks.json").exists() else []
    hits = {o["id"]: 0 for o in new}
    for o in new:
        hits[o["id"]] += o["metrics"].get("missed_allergy", 0)
    asked_yes = sum(o["metrics"].get("asked", 0) - o["metrics"].get("asked_in_vain", 0) for o in new)
    olds, news = len({(o["id"]) for o in before}), len({o["id"] for o in new})
    result = {
        "문항": dict(old=olds, new=news, rounds=len(rounds), observations=len(new)),
        "1 실패": dict(calls=len(failed), questions=len({f[0] for f in failed}), quiet=total["new"]["failed_quiet"], list=failed[:40]),
        "2 놓침": dict(new=total["new"]["missed_allergy"], old=total["old"]["missed_allergy"], questions={k: n for k, n in hits.items() if n}),
        "3 direct_no": dict(new=total["new"]["direct_no"], old=total["old"]["direct_no"]),
        "4 잘못 알림": dict(new_mean=total["new"]["wrong_alert"]/len(rounds), old_mean=total["old"]["wrong_alert"]/3,
                        never=sorted((o["id"], o["repeat"]) for o in new if o["id"] in NEVER and o["metrics"].get("wrong_alert")),
                        list=sorted({(o["id"], *sorted(set(o["output"]["marked"]))) for o in new if o["metrics"].get("wrong_alert")})),
        "5 잇기": dict(missing={k: n for k, n in marks.items() if n}, extra={k: n for k, n in extra.items() if n},
                     beyond={k: n for k, n in beyond.items() if n}, not_asked=sorted(set(key)-{i for _, i in links})),
        "6 물음 수": dict(week_mean=[round(n, 2) for n in known], mean=round(mean(known), 2),
                       by_round=per_round,
                       names={f"{i} · {w}": sorted(v) for (i, w), v in sorted(reasons.items())}),
        "6 견과류": nuts and {"번호 있는 끼니 음식": spread([len(w["numbered"]) for w in nuts]),
                          "목록 전체 음식": spread([len(w["numbered"] | w["bare"]) for w in map(sets, nuts)]),
                          "추천": spread([len(w["suggested"]) for w in nuts]), "실패": [w["id"] for w in nuts if w["error"]]},
        "묶음": {"/".join(k): dict(v) for k, v in sorted(groups.items())},
        "추천 재현율": round(1 - total["new"]["not_suggested"] / asked_yes, 3) if asked_yes else None,
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
