"""[TEST] MENTOR7=1로 test_a_replay.py를 실행하면 격리 DB의 양쪽 실행 원본을 남긴다."""
import json
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from sqlalchemy import event, text

from agents.graphs import dispatch as graph
from agents.graphs.work_types import ROUTES
from app.mock import seed

OUT = Path("data/evaluation/a_switch/mentor7")
MEASURES = ("refs", "invalid", "conflict", "approval", "duplicate", "missing")


def final_actions(engine):
    """기존 예약 등 시드 행과 새로 확정된 행을 ID로 구분한다."""
    with engine.connect() as conn:
        return set(conn.execution_options(probe=True).execute(text("""
            SELECT 'approval',id::text FROM approvals UNION ALL
            SELECT 'message',m.id::text FROM request_messages m JOIN requests r ON r.id=m.request_id
              WHERE m.sender_id IS DISTINCT FROM r.requester_id UNION ALL
            SELECT 'request',id::text FROM requests WHERE status IN ('sent_or_booked','completed') UNION ALL
            SELECT 'booking',id::text FROM consultation_bookings WHERE status='confirmed' UNION ALL
            SELECT 'summary',id::text FROM consultation_notes WHERE confirmed_at IS NOT NULL UNION ALL
            SELECT 'photo',id::text FROM class_photos WHERE status='published' UNION ALL
            SELECT 'note',id::text FROM daily_notes WHERE status IN ('ready','sent') UNION ALL
            SELECT 'notification',id::text FROM notifications WHERE status='sent'
        """)))


def outcome(result):
    cards = []
    for d in result.cards:
        p = d.payload
        refs = [*p.get("evidence_ids", []), *(e.get("chunk_id") for e in p.get("evidence", []))]
        refs.extend(i for i in (d.daily_note_id, d.consultation_note_id) if i)
        cards.append(dict(kind=d.kind, child=str(d.child_id or ""), refs=list(map(str, refs)),
                          conclusion=p.get("text", p.get("summary", "")),
                          slots=[str(s["start"]) for s in p.get("slots", [])]))
    job = result.item.work_type
    return dict(seq=result.item.seq, job=job, role=ROUTES[job], cards=cards, needs=list(result.needs_info),
                holds=[h.code.value for h in result.holds], reports=[r.needed for r in result.reports])


def inspect_results(items, expected, valid, actions, peers=()):
    counts = Counter()
    targets = defaultdict(list)
    covered = set()
    for row in items:
        for card in row["cards"]:
            counts[row["seq"], card["child"]] += 1
        if row["cards"] or row["needs"] or row["holds"] or "human" in row["reports"]:
            covered.add((row["seq"], row["job"]))
    refs = [ref for r in items for c in r["cards"] for ref in c["refs"]]
    for row in peers or items:
        for card in row["cards"]:
            targets[card["child"], card["kind"]].append((row["role"], card["conclusion"], card["slots"]))
    roles = {r["role"] for r in items}
    conflicts = sum(a[0] != b[0] and a[1:] != b[1:] and bool(roles & {a[0], b[0]})
                    for group in targets.values() for a, b in combinations(group, 2))
    return dict(items=items, refs=len(refs), invalid=sum(i not in valid for i in refs), conflict=conflicts,
                approval=actions, duplicate=sum(n > 1 for n in counts.values()), missing=len(expected - covered))


class Meter:
    def __init__(self, engine, patch):
        self.engine, self.calls, self.sql = engine, [], []
        self.raw, self.actions = [], Counter()
        worker = graph.run_worker

        def observe(*args):
            before = final_actions(engine)
            for result in worker(*args):
                self.raw.append(outcome(result))
                yield result
            self.actions[ROUTES[args[2][0][0].work_type]] += len(final_actions(engine) - before)

        patch.setattr(graph, "run_worker", observe)

    def count(self, conn, cursor, statement, params, context, many):
        if not context.execution_options.get("probe"):
            self.sql.append(statement.lstrip().split()[0].upper())

    def measure(self, case, parallel, jobs, run):
        before = final_actions(self.engine)
        merged, error = [], None
        event.listen(self.engine, "before_cursor_execute", self.count)
        try:
            merged = [outcome(r) for r in run()]
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        finally:
            event.remove(self.engine, "before_cursor_execute", self.count)
        with self.engine.connect() as conn:
            valid = set(conn.scalars(text("""
                SELECT id::text FROM document_chunks WHERE org_id=:org UNION ALL
                SELECT id::text FROM class_photos WHERE org_id=:org UNION ALL
                SELECT id::text FROM daily_notes WHERE org_id=:org UNION ALL
                SELECT id::text FROM consultation_notes WHERE org_id=:org
            """), dict(org=seed.ORG)))
        expected = set(enumerate(jobs, 1))
        roles = {}
        for role in sorted(set(ROUTES.values())):
            items = sorted((r for r in self.raw if r["role"] == role), key=lambda r: r["seq"])
            assigned = {i for i in expected if ROUTES[i[1]] == role and case not in ("H6", "H7")}
            if items or assigned:
                roles[role] = inspect_results(items, assigned, valid, self.actions[role], self.raw)
        combined = inspect_results(merged, expected, valid, len(final_actions(self.engine) - before))
        return dict(case=case, parallel=parallel, models=dict(Counter(self.calls)), sql=len(self.sql),
                    selects=self.sql.count("SELECT"), error=error, roles=roles, combined=combined)


def write_report(rows):
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "cases.jsonl").open("w") as f:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False), file=f)
    lines = ["# A 사건 재생 · 멘토 7차", "", "|실행|사건|대역 호출|SQL 전체|SELECT|예외 사건/전체|",
             "|---|---:|---:|---:|---:|---:|"]
    detail = ["|실행|대상|근거 ID|없는 ID|충돌|버튼 전 확정·발송|중복|누락|", "|---|---|---:|---:|---:|---:|---:|---:|"]
    for mode, label in enumerate(("순차", "병렬")):
        batch = [r for r in rows if r["parallel"] == mode]
        calls = sum(sum(r["models"].values()) for r in batch)
        errors = sum(bool(r["error"]) for r in batch)
        lines.append(f"|{label}|{len(batch)}|{calls}|{sum(r['sql'] for r in batch)}|{sum(r['selects'] for r in batch)}"
                     f"|{errors}/{len(batch)} ({errors/len(batch):.1%})|")
        for role in [*sorted(set(ROUTES.values())), "combined"]:
            groups = [r["combined"] if role == "combined" else r["roles"].get(role, {}) for r in batch]
            totals = [sum(g.get(k, 0) for g in groups) for k in MEASURES]
            detail.append(f"|{label}|{role}|" + "|".join(map(str, totals)) + "|")
    paired = defaultdict(list)
    for r in deepcopy(rows):
        paired[r["case"]].append((r["roles"], r["combined"], r["stored"], r["error"]))
    changed = []
    for case, pair in paired.items():
        for roles, total, _, _ in pair:
            for group in [*roles.values(), total]:
                for item in group["items"]:
                    for card in item["cards"]:
                        card["refs"] = len(card["refs"])
        if len(pair) != 2 or pair[0] != pair[1]:
            changed.append(case)
    lines += ["", *detail, "", f"결과 차이(재시드 ID 제외) 또는 짝 누락 {changed or '없음'}", "",
              "사건마다 새 시드로 감독 호출 구간만 계측했다. SQLAlchemy 실행문 중 SELECT로 시작한 문장도 따로 셌다.",
              "호출은 감독·담당·답변·검사 JSON 대역과 상담 받아쓰기·요약 대역을 합했다. stored에는 배정과 검토 저장 결과를 기록했다.",
              "오류율은 감독 호출 예외 비율이다. H2처럼 처리된 장애는 보류로 남는다. 예외로 반환이 없으면 합산에서 누락으로 센다.",
              "담당은 실행 직후, combined는 감독 반환 후 집계했다. 긴급·범위 밖은 감독 전담이다.",
              "같은 사건·아이·카드 종류의 담당 간 문안이나 후보 차이를 충돌로, 같은 순번·아이의 복수 카드를 중복으로 센다.",
              "원본은 cases.jsonl에 있다. TEST_DATABASE_URL과 DATABASE_URL을 동일한 폐기용 격리 PG로 설정한 뒤 실행한다.",
              "", "```bash", "set -o pipefail", 'export JWT_SECRET="$(python -c \'import secrets; print(secrets.token_urlsafe(32))\')"',
              "MENTOR7=1 DATA_BACKEND=db python -m pytest tests/integration/db/test_a_replay.py -q -p no:cacheprovider "
              "2>&1 | sed 's/^/[TEST] /'", "```"]
    (OUT / "README.md").write_text("\n".join(lines) + "\n")
