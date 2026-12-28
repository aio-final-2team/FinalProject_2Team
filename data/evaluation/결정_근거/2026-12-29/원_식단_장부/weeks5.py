"""[TEST] 공개 식단 한 주를 올린 사람에게 견과류를 물을 때 목록에 오르는 음식과 AI의 추천. 앱 코드가 있는 최상위에서 실행한다."""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from probe import failure_reason, numbered_meal  # noqa: E402
from app.modules.documents import menu_questions  # noqa: E402

CLASS = ("난류", "우유", "땅콩", "견과류", "새우", "복숭아", "돼지고기")


def public_weeks():
    """정답표의 음식과 번호로 만든 끼니. 식단 읽기 결과와 상관없다."""
    out = {}
    for c in json.loads((HERE / "cases.json").read_text()):
        if c["type"] == "menu" and c["group"] == "public":
            meals = [numbered_meal(foods, c["answer"]["legend"]) for foods in c["answer"]["items"]]
            out[c["id"]] = [dict(m, known=menu_questions.listed(m)) for m in meals]
    return out


def asks(meals, item, link):
    """(번호가 붙은 끼니, 번호가 하나도 없는 끼니)에서 묻는 음식 이름."""
    out = (set(), set())
    for m in meals:
        for d in m["dishes"]:
            if menu_questions.verdict(item, d["name"], list(d["names"].values()), m["known"], {item: link})[0] == "ask":
                out[not m["known"]].add(d["name"])
    return tuple(map(sorted, out))


def main(path):
    from app.core import ai_runs
    ai_runs.record = lambda **_: None
    key = json.loads((HERE / "r5/link_key.json").read_text())["견과류"]
    weeks = []
    for name, meals in public_weeks().items():
        numbered, bare = asks(meals, "견과류", (tuple(key["names"]), key["beyond"], ()))
        picks, error = [], None
        try:
            picks = menu_questions.suggest("견과류", sorted({*numbered, *bare}))
        except Exception as problem:
            error = failure_reason(problem)
        weeks.append(dict(id=name, numbered=numbered, bare=bare, suggested=picks, error=error))
    with path.open("x") as file:
        json.dump(dict(weeks=weeks), file, ensure_ascii=False)
    print("[TEST] 견과류 추천", len(weeks), "주, 실패", sum(bool(w["error"]) for w in weeks))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
