"""[TEST] 공개 식단의 진짜 음식 이름을 앱 함수 그대로 읽힌다. 앱 코드가 있는 최상위에서 실행한다.

weeks6.py weeks <출력> <회> <k/n>  94주 가운데 n묶음 중 k번째
weeks6.py links <출력> <회>        견과류 품목 잇기만
"""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from probe import Watched, numbered_meal  # noqa: E402
from app.modules.documents import menu_questions as app  # noqa: E402

CLASS = ("난류", "우유", "땅콩", "견과류", "새우", "복숭아", "돼지고기")


def public_weeks():
    """정답표의 음식과 번호로 만든 끼니. 식단 읽기 결과와 상관없다."""
    out = {}
    for c in json.loads((HERE / "cases.json").read_text()):
        if c["type"] == "menu" and c["group"] == "public":
            meals = [numbered_meal(foods, c["answer"]["legend"]) for foods in c["answer"]["items"]]
            out[c["id"]] = [(d["name"], tuple(d["names"].values()), app.listed(m), tuple(sorted(m["listed"])))
                            for m in meals for d in m["dishes"]]
    return out


def read_week(foods, links):
    """numbered·bare는 앱이 올린 사람에게 물을 음식, unread는 읽기에 실패해 다시 읽을 때까지 물음으로 남는 음식이다. names는 번호 없는 끼니까지 넣어 이름을 어떻게 읽는지 본 것이다."""
    seen = Watched(app)
    seen.store.update(links)
    with seen:
        pairs = {(item, name, labels, listed) for item in CLASS for name, labels, listed, _ in foods}
        known = app.learn(pairs)
        first, before = len(seen.reads) + len(seen.links), dict(seen.store)
        if not seen.failed:  # 같은 주를 한 번 더 넣는다. 저장한 답을 쓰면 AI를 부르지 않는다.
            assert app.learn(pairs) == known and seen.store == before
        again = None if seen.failed else len(seen.reads) + len(seen.links) - first
        unnumbered = {(item, name, labels, full) for item in CLASS for name, labels, listed, full in foods if not listed}
        extra = app.learn(unnumbered)
    asked = {item: dict(numbered=set(), bare=set(), unread=set()) for item in CLASS}
    for item, name, labels, listed in pairs:
        kind = app.verdict(item, name, labels, listed, known)[0]
        if kind in ("ask", "unread"):
            asked[item]["unread" if kind == "unread" else "numbered" if listed else "bare"].add(name)
    return dict(asked={i: {k: sorted(v) for k, v in kinds.items()} for i, kinds in asked.items()}, again=again,
                names=[[*key, value] for key, value in sorted((k, v) for k, v in (known | extra).items() if isinstance(k, tuple))],
                reads=seen.reads, links=seen.links, failed=seen.failed)


def main(mode, path, rounds, part="1/1"):
    from app.core import ai_runs
    ai_runs.record = lambda **_: None
    k, n = map(int, part.split("/"))
    with Path(path).open("x") as file:
        for r in range(1, int(rounds) + 1):
            with Watched(app) as seen:
                app.learn({("견과류", "", (), ())})
            row = dict(repeat=r, linked=seen.linked(["견과류"]), links=seen.links, failed=seen.failed)
            file.write(json.dumps(dict(row, kind="links"), ensure_ascii=False)+"\n")
            for name, foods in list(public_weeks().items())[k-1::n] if mode == "weeks" else ():
                file.write(json.dumps(dict(read_week(foods, seen.store), kind="week", id=name, repeat=r), ensure_ascii=False)+"\n")
                file.flush()
    print("[TEST]", mode, part, rounds, "회 끝")


if __name__ == "__main__":
    main(*sys.argv[1:])
