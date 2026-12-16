"""기본 사건과 묶음별 사건을 합치고 준비된 템플릿에서 근거 번호를 찾아요."""

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from sqlalchemy import text

from tools.eval_compare import env, seed_extra
from tools.eval_compare.run import OUTPUT


def mixed_order(cases):
    """각 종류를 섞은 뒤 전체 구간에 비율대로 나눠 배치해요."""
    rng = random.Random(10736)
    groups = defaultdict(list)
    for case in cases:
        groups[case["category"]].append(case["id"])
    positions = []
    for ids in groups.values():
        rng.shuffle(ids)
        positions.extend(((i + rng.random()) / len(ids), key) for i, key in enumerate(ids))
    return [key for _, key in sorted(positions)]


def chunk_ids(conn, folder):
    from app.mock import seed
    from db.seeds import documents

    codes = {}
    for path in documents.fixture_files() + seed_extra.documents_in(folder):
        doc = documents.parse_document(path.read_text(encoding="utf-8"))
        codes[doc.content_sha256] = doc.meta.id
    rows = conn.execute(text("""
        SELECT d.content_sha256, c.chunk_index, c.id FROM document_chunks c
        JOIN documents d ON (d.id,d.org_id)=(c.document_id,c.org_id)
        WHERE d.org_id=:org AND d.status='active'
    """), {"org": seed.ORG})
    return {f"doc:{codes[sha]}#{index + 1}": cid for sha, index, cid in rows if sha in codes}


def resolve_evidence(cases, lookup):
    missing = []
    for case in cases:
        for groups in case["evidence_ids"].values():
            for group in groups:
                for i, value in enumerate(group):
                    if isinstance(value, str) and value.startswith("doc:"):
                        if value in lookup:
                            group[i] = lookup[value]
                        else:
                            missing.append(f"{case['id']} {value}")
    return missing


def merge(folder):
    if folder.resolve() == OUTPUT.resolve() or (folder / "cases.json.sha256").exists():
        raise ValueError("1차 또는 동결한 폴더에는 합칠 수 없어요")
    signatures = json.loads((folder / "v1_signatures.json").read_text())
    cases = [dict(c, origin="v1", signature=signatures[c["id"]]) for c in json.loads((OUTPUT / "cases.json").read_text())]
    reviews = [(OUTPUT / "CASES_REVIEW.md").read_text().rstrip()]
    for part in seed_extra.parts(folder):
        cases.extend(json.loads((part / "cases.json").read_text()))
        reviews.append((part / "review.md").read_text().strip())
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("사건 ID 중복")
    if env.template_ready(folder):
        with env.restore(folder) as engine, engine.connect() as conn:
            missing = resolve_evidence(cases, chunk_ids(conn, folder))
        if missing:
            for item in missing:
                print(f"[TEST] 근거 조각 누락 {item}")
            return 1
    else:
        print("[TEST] 템플릿 준비 전이라 문서 자리표를 유지해요. 준비 후 다시 합쳐 주세요.")
    for name, data in (("cases", cases), ("order", mixed_order(cases))):
        (folder / f"{name}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    (folder / "CASES_REVIEW.md").write_text("\n\n".join(reviews) + "\n")
    print(f"[TEST] 시연 포함 {len(cases)}건 합침")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    env.configure()
    raise SystemExit(merge(parser.parse_args().folder.resolve()))
