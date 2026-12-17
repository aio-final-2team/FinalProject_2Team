"""FB-035-1. 가상 사진과 저장된 얼굴만 읽고 전송 허용 여부에서 멈춘다."""

import csv
import itertools
import runpy
from pathlib import Path

import numpy as np

from agents.photos.decide import decide
from agents.photos.faces import FIXTURE_DIR
from agents.photos.quality import is_blurry
from app.core.class_photos import can_send_to_ai

HERE = Path(__file__).resolve().parent
base = runpy.run_path(str(HERE.parent / "2026-12-14_햇님반_두_반" / "measure.py"))
ORDER = (7, 13, 18, 2, 5, 11)
RULES = {"before": base["decide_before"], "after": decide}


def match(faces, truth, refs):
    """정답표에는 얼굴 위치가 없다. 채점에만 정면·옆면과의 닮음 합이 가장 큰 일대일 짝을 쓴다."""
    if not truth or not faces:
        return [None] * len(faces)
    scores = [{k: max(np.asarray(refs[k]) @ f.emb) for k in truth} for f in faces]
    keys = sorted(truth) + [None] * max(0, len(faces) - len(truth))
    return max(itertools.permutations(keys, len(faces)),
               key=lambda order: sum(row.get(k, 0) for row, k in zip(scores, order)))


def checks():
    scope = dict(classroom_children={"a"}, gallery_children={"a"}, face_consented={"a"})
    for ids, ok in [([], False), (["a"], True), (["b"], False), ([None], False),
                    (["a", None], False), (["a", "b"], False)]:
        assert can_send_to_ai([{"child_id": k} for k in ids], {"a"}, **scope) is ok
    print("[TEST] 동의·미동의·미확정·섞임·빈 목록 확인 통과", flush=True)


def photos():
    star, directions = base["star"]()
    sun = base["sun"]()
    refs = {**star["refs"], **sun["refs"]}
    directions.update(sun["directions"])
    confirmed = {**star["confirmed"], **sun["confirmed"]}
    full = {k: refs[k] + directions[k] + confirmed[k] for k in refs}
    groups = {"star": (star, set(star["keys"]) - {"SEED-BADA"}),
              "sun": (sun, set(sun["keys"]) | {"SEED-BADA"})}
    cases = []
    for name, (data, members) in groups.items():
        assert len(members) == 20
        for path in data["test"]:
            photo = data["photos"][path]
            truth = {c["key"] for c in photo["children"]}
            faces = data["faces"][path]
            assert truth <= full.keys()
            cases.append((name, members, path, photo["kind"], truth, faces, match(faces, truth, refs),
                          not is_blurry((FIXTURE_DIR / path).read_bytes())))
    assert len(full) == 40 and len(cases) == 195
    return {"M": full, "A": refs}, cases


def joined(items):
    return "|".join(k or "-" for k in items)


def measure(galleries, cases):
    for size in (0, 2, 3, 4, 6):
        missing = {f"{prefix}-{i:02}" for prefix in ("C4", "H5") for i in ORDER[:size]}
        for mode, full in galleries.items():
            gallery = {k: v for k, v in full.items() if k not in missing}
            allowed = set(gallery)
            assert len(allowed) == 40 - 2 * size
            for rule, judge in RULES.items():
                for name, members, path, kind, truth, faces, expected, sharp in cases:
                    rows = judge(faces, "fb035", gallery, members, allowed)
                    ok = can_send_to_ai(rows, allowed, classroom_children=members,
                                        gallery_children=set(gallery), face_consented=allowed)
                    tags = [r["child_id"] for r in rows]
                    assert {k for k in tags if k} <= members & allowed
                    assert ok == (bool(tags) and members <= allowed and all(k in allowed for k in tags))
                    errors = [f"{k}>{t}" for k, t in zip(expected, tags) if k in missing and t]
                    mine = truth & members
                    yield dict(mode=mode, size=size, rule=rule, group=name, file=path, kind=kind,
                               truth=joined(sorted(truth)), missing=joined(sorted(truth & missing)),
                               expected=joined(expected), tags=joined(tags), errors=joined(errors),
                               wrong=len(errors), blocked=len(errors) if not ok else 0,
                               pass_ai=int(ok), sharp=int(sharp), extra_tags=len(set(tags) - mine - {None}),
                               hit=len(set(tags) & mine) if kind in base["SCENES"] else 0)


def compare(rows, original):
    """전송 판정 이외의 모든 열이 같아야 같은 사진과 같은 자동 표시로 비교할 수 있다."""
    for row in rows:
        old = next(original)
        for field, value in row.items():
            if field not in ("pass_ai", "blocked"):
                assert old[field] == str(value), (row["file"], field)
        assert row["pass_ai"] <= int(old["pass_ai"])
        assert not (row["wrong"] and row["pass_ai"])
        # 선명하고 원래 허용된 사진 중 얼굴 0개는 규칙 1에서 이미 빠진다.
        lost = row["sharp"] and int(old["pass_ai"]) and not row["pass_ai"]
        row["lost_rule1"] = int(lost and not row["tags"])
        row["lost_rule2"] = int(lost and bool(row["tags"]))


def main():
    checks()
    galleries, cases = photos()
    writer = None
    with (HERE / "results.csv").open(encoding="utf-8", newline="") as baseline, \
            (HERE / "results_after.csv").open("w", encoding="utf-8", newline="") as file:
        original = csv.DictReader(baseline)
        for key, group in itertools.groupby(measure(galleries, cases), lambda r: (r["size"], r["mode"], r["rule"])):
            rows = list(group)
            compare(rows, original)
            if writer is None:
                writer = csv.DictWriter(file, fieldnames=rows[0], lineterminator="\n")
                writer.writeheader()
            assert len(rows) == len(cases)
            writer.writerows(rows)
            if key[:2] == (0, "M"):
                hits = [sum(r["hit"] for r in rows if r["group"] == g) for g in ("star", "sun")]
                assert hits == ([170, 140] if key[2] == "before" else [193, 146])
                assert not sum(r["extra_tags"] for r in rows)
            affected = [r for r in rows if r["missing"]]
            # 사진 단위 정답으로도 빠진 아이 사진에서 명단에 없는 표시 수를 교차 확인한다.
            assert all(r["wrong"] == r["extra_tags"] for r in affected)
            print("[TEST]", *key, "빠진 아이 사진", len(affected), "허용", sum(r["pass_ai"] for r in affected),
                  "오연결", sum(r["wrong"] for r in affected), "차단", sum(r["blocked"] for r in affected),
                  "오연결 사진", sum(bool(r["wrong"]) for r in affected),
                  "그중 허용", sum(r["pass_ai"] for r in affected if r["wrong"]),
                  "선명·허용", sum(r["sharp"] * r["pass_ai"] for r in affected),
                  "전체 중 규칙 2로 제외(별빛·햇님)",
                  [sum(r["lost_rule2"] for r in rows if r["group"] == g) for g in ("star", "sun")], flush=True)
        assert next(original, None) is None


if __name__ == "__main__":
    main()
