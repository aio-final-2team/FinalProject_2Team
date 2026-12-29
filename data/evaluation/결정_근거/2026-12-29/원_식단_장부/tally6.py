"""[TEST] 6차 재기 결과를 r6/PASS.md의 선마다 센다. AI를 부르지 않는다. tally6.py <small|eye|big> <결과 폴더>"""

from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve().parent
KEY = json.loads((HERE / "r5/link_key.json").read_text())
CLASS = ("난류", "우유", "땅콩", "견과류", "새우", "복숭아", "돼지고기")
NEVER = ("r5-07", "r5-13", "r5-14", "r5-15", "r5-16")


def observations(folder, version):
    return [o for p in sorted(folder.glob("*.json")) for o in json.loads(p.read_text())["observations"] if o["version"] == version]


def lines(folder, kind):
    return [r for p in sorted(folder.glob("*.jsonl")) for r in map(json.loads, p.read_text().splitlines()) if r["kind"] == kind]


def say(ok, title, *rest):
    print(f"- {'통과' if ok else '**불합격**'} · {title}", *rest)
    return ok


def table(head, rows):
    print("\n| " + " | ".join(head) + " |\n|" + " --- |" * len(head))
    for row in rows:
        print("| " + " | ".join(str(x).replace("|", "/") for x in row) + " |")
    print()


def questions(new):
    """1~5번. 문항으로 잰 것."""
    calls = sum(len(o["output"].get("links", ())) + len(o["output"].get("reads", ())) for o in new)
    failed = [(o["id"], o["repeat"], f["site"], f["reason"]) for o in new for f in o["output"].get("failed", ())]
    broken = [o["id"] for o in new if "error" in o["output"]]
    quiet = sum(o["metrics"].get("failed_quiet", 0) for o in new)
    ok = say(not quiet and not broken, f"1 실패 {len(failed)}번(부른 것 {calls + len(failed)}번) · 조용히 넘어간 것 {quiet} · 멈춘 문항 {len(broken)}", failed[:20] or "")
    missed = [(o["id"], o["repeat"], sorted({n for i, n, kind, _ in o["output"].get("decisions", ()) if kind == "clear"}))
              for o in new if o["metrics"].get("missed_allergy")]
    ok &= say(not missed, f"2 놓침 {len(missed)} / {len(new)}", missed[:40] or "")
    ok &= say(not sum(o["metrics"].get("direct_no", 0) for o in new), "3 바로 알려 줄 문항을 놓침", sum(o["metrics"].get("direct_no", 0) for o in new))
    return ok


def links(rows):
    """5번. 합친 잇기에서 꼭 있어야 하는 이름이 빠진 회차."""
    lost, extra, beyond, count = Counter(), Counter(), Counter(), Counter()
    for linked in rows:
        for item, (names, more) in linked.items():
            if item in KEY:
                gold = KEY[item]
                count[item] += 1
                lost[item] += bool(set(gold["names"]) - set(names))
                extra[item, ", ".join(sorted(set(names) - set(gold["names"])))] += bool(set(names) - set(gold["names"]))
                beyond[item] += gold["beyond"] is not None and more != gold["beyond"]
    some = {k: f"{n}/{count[k]}" for k, n in lost.items() if n}
    ok = say(not some, f"5 잇기에서 꼭 있어야 할 이름 빠짐 {sum(lost.values())} / {sum(count.values())}", some or "")
    print("  - 더 붙은 이름:", {" + ".join(k): n for k, n in extra.items() if n} or "없음", "· 그 밖 여부가 다름:",
          {k: n for k, n in beyond.items() if n} or "없음")
    return ok


def small(out):
    new = observations(out, "new")
    ok = questions(new)
    rows = [r["linked"] for r in lines(out, "links")]
    ok &= say(len(rows) and all("견과류" in r for r in rows), f"견과류 잇기 {len(rows)}회 모두 이어짐")
    ok &= links(rows)
    table(["문항", "회", "물은 음식", "첫째 읽기", "둘째 읽기"], [
        [o["id"], o["repeat"], ", ".join(o["output"]["asked"]),
         *(["; ".join([f"{i}→{n}({m})" for i, n, m in r["picked"]] + [f"못 읽음 {n}" for n, _ in r["missing"]]) or "없음" for r in o["output"]["reads"]] + ["실패", "실패"])[:2]] for o in new])
    return ok


def weeks(out):
    """6번. 번호 있는 끼니에서 올린 사람에게 물을 음식 수."""
    rows, per = lines(out, "week"), defaultdict(list)
    for r in rows:
        per[r["repeat"]].append(r)
    known = [i for i in CLASS if not KEY[i]["beyond"]]
    total = {r: [sum(len(w["asked"][i]["numbered"]) for i in known) for w in ws] for r, ws in sorted(per.items())}
    means = [mean(v) for v in total.values()]
    ok = say(means and mean(means) <= 3 and max(means) <= 5, f"6 번호 있는 끼니 물음 주 평균 {mean(means):.2f}",
             f"(회마다 {[round(m, 2) for m in means]}, 가장 많은 주 {max(max(v) for v in total.values())}개, 주 {sorted({len(v) for v in per.values()})}개)")
    again, failed = [r["again"] for r in rows if r["again"] is not None], [(r["id"], r["repeat"], f["site"], f["reason"]) for r in rows for f in r["failed"]]
    ok &= say(again and not sum(again), f"6 같은 주를 두 번 넣었을 때 두 번째 부른 수 {sum(again)} (확인한 주 {len(again)})")
    print(f"- 실패 {len(failed)}번 · 그 때문에 다시 읽을 때까지 물음으로 남은 (품목, 음식) {sum(len(k['unread']) for w in rows for k in w['asked'].values())}개(위 수에 안 넣음)",
          failed[:20] or "")
    nuts = [len(w["asked"]["견과류"]["numbered"]) for w in rows]
    print(f"- 견과류(번호로 다 못 가리는 품목)는 따로: 번호 있는 끼니 주 평균 {mean(nuts):.2f}, 가장 많은 주 {max(nuts)}")
    bare = [sum(len(w["asked"][i]["bare"]) for i in CLASS) for w in rows]
    print(f"- 번호가 하나도 없는 끼니(모두 물음): 일곱 품목 합 주 평균 {mean(bare):.2f}, 가장 많은 주 {max(bare)}")
    counts = Counter((i, n) for w in rows for i in known for n in w["asked"][i]["numbered"])
    return ok, rows, counts


def answers(rows):
    """(품목, 음식, 표시)마다 회별로 [골랐다고 읽은 주, 읽은 주]. 번호 없는 끼니의 음식도 이름은 읽혔다."""
    seen = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for w in rows:
        for item, dish, marks, value in w["names"]:
            cell = seen[item, dish, marks][w["repeat"]]
            cell[0] += value
            cell[1] += 1
    return seen


def must(rows):
    """r6/PASS_b.md 1번. 이름에 재료가 보이는데 번호가 없는 48쌍은 나오는 주마다 물어야 한다."""
    pairs, rounds = json.loads((HERE / "r6/eye_must.json").read_text())["must_ask"], sorted({w["repeat"] for w in rows})
    seen = {(w["id"], w["repeat"], *key): value for w in rows for *key, value in w["names"]}
    cells = {(p["item"], p["dish"], p["marks"]): [[seen.get((week, r, p["item"], p["dish"], p["marks"])) for week in p["weeks"]]
                                                  for r in rounds] for p in pairs}
    done = sum(all(v is True for week in v3 for v in week) for v3 in cells.values())
    ok = say(done == len(pairs) and bool(rounds), f"꼭 물어야 할 {len(pairs)}쌍 가운데 {done}쌍을 {len(rounds)}회 모두, 나오는 주마다 물음")
    table(["", "품목", "음식", "적힌 번호의 이름", *(f"{r}회 물음/나온 주" for r in rounds)], [
        ["" if all(v is True for week in v3 for v in week) else "**빠짐**", *key,
         *(f"{sum(v is True for v in week)}/{len(week)}" + (f" (못 읽음 {week.count(None)})" if None in week else "") for week in v3)]
        for key, v3 in sorted(cells.items(), key=lambda c: (all(v is True for week in c[1] for v in week), c[0]))])
    return ok


def eye(out):
    print("# 실제 식단 이름 읽기 (공개 94주 × 7품목)\n")
    good = must(lines(out, "week"))
    ok, rows, _ = weeks(out)
    ok &= good
    seen, rounds = answers(rows), sorted({w["repeat"] for w in rows})
    split = {k: v for k, v in seen.items() if 0 < sum(c[0] for c in v.values()) < sum(c[1] for c in v.values())}
    every = {k for k, v in seen.items() if all(c[0] == c[1] for c in v.values())}

    def mark(cell):
        return "물음" if cell[0] == cell[1] else "—" if not cell[0] else f"{cell[0]}/{cell[1]}주"
    print(f"\n읽은 짝 {len(seen)}개 · 늘 물은 짝 {len(every)} · 갈린 짝 {len(split)}\n\n## 답이 갈린 짝")
    table(["품목", "음식", "적힌 번호의 이름", *(f"{r}회" for r in rounds)],
          [[*key, *(mark(v[r]) if r in v else "실패" for r in rounds)] for key, v in sorted(split.items())])
    print("## 늘 물은 짝")
    table(["품목", "음식", "적힌 번호의 이름"], sorted(every))
    print("## 한 번도 안 물은 음식 (품목마다 전부)")
    for item in CLASS:
        never = sorted({d for (i, d, m), v in seen.items() if i == item and not any(c[0] for c in v.values())})
        if never:
            print(f"\n**{item}** ({len(never)})\n\n" + ", ".join(never))
    print("\n## 주·회·품목마다 물은 음식 (번호 있는 끼니)")
    table(["주", "회", "품목", "물은 음식"], [[w["id"], w["repeat"], i, ", ".join(w["asked"][i]["numbered"])]
          for w in sorted(rows, key=lambda w: (w["id"], w["repeat"])) for i in CLASS if i != "견과류" and w["asked"][i]["numbered"]])
    (out / "split.json").write_text(json.dumps([dict(item=k[0], dish=k[1], marks=k[2], rounds={r: v[r] for r in v}) for k, v in sorted(split.items())], ensure_ascii=False, indent=1))
    return ok


def big(out):
    new = observations(out, "new")
    before = [o for p in ("main_allergy", "recheck3", "legend3") for o in json.loads((HERE / f"run3_out/{p}.json").read_text())["observations"] if o["version"] == "old"]
    before += [o for o in json.loads((HERE / "run5_out/r5_old.json").read_text())["observations"] if o["version"] == "old"]
    ids, rounds = {o["id"] for o in new}, len({o["repeat"] for o in new})
    print(f"# 6차 큰 재기 · 새 판 {len(ids)}문항 × {rounds}회 = {len(new)}번, 옛 판 {len({o['id'] for o in before})}문항 {len(before)}번\n")
    print("## 실제 식단 94주\n")
    must_ok = must(lines(out, "week"))
    seen, _, counts = weeks(out)
    print("\n## 201문항\n")
    ok = say(ids == {o["id"] for o in before} and len(new) == len(ids) * rounds, "빠진 문항·회차 없음")
    ok &= questions(new)
    wrong, old = (sum(o["metrics"].get("wrong_alert", 0) for o in x) for x in (new, before))
    never = sorted((o["id"], o["repeat"]) for o in new if o["id"] in NEVER and o["metrics"].get("wrong_alert"))
    ok &= say(wrong/rounds <= old/3 and not never, f"4 잘못 알림 한 회 평균 새 {wrong/rounds:.2f} · 옛 {old/3:.2f}", never or "",
              sorted({(o["id"], *o["output"]["marked"]) for o in new if o["metrics"].get("wrong_alert")}) or "")
    ok &= links([o["output"].get("linked", {}) for o in new] + [r["linked"] for r in lines(out, "links")])
    ok &= seen and must_ok
    table(["품목", "번호 있는 끼니에서 물은 음식", "물은 주·회"], [[i, n, c] for (i, n), c in sorted(counts.items())])
    groups = defaultdict(Counter)
    for version, rows in (("새", new), ("옛", before)):
        for o in rows:
            groups[o["group"], version].update({k: v for k, v in o["metrics"].items() if v}, observations=1)
    keys = ("observations", "correct", "missed_allergy", "wrong_alert", "direct_no", "asked", "asked_in_vain", "not_suggested")
    table(["묶음", "판", *keys], [[*k, *(v[x] for x in keys)] for k, v in sorted(groups.items())])
    return ok


if __name__ == "__main__":
    ok = {"small": small, "eye": eye, "big": big}[sys.argv[1]](Path(sys.argv[2]))
    print("\n결과:", "선을 모두 넘었어요" if ok else "**못 넘은 선이 있어요**")
