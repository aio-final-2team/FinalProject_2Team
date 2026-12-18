"""감독의 업무 배정과 담당의 검토 결과를 사건·회차별로 기록해요."""

import json

from sqlalchemy import text

from agents.guardrails.sensitive import mask_nested

from . import DESIGN


class Dispatch:
    def __init__(self, engine, event):
        self.engine = engine
        self.key = dict(event=event.id, version=event.version)

    def assign(self, job, report=None):
        """감독이 처음 배정한 경우만 True. 보고를 받아도 같은 업무를 다시 열지 않아요."""
        with self.engine.begin() as conn:
            return bool(conn.scalar(text("""
                INSERT INTO design_a.dispatch (event_id,version,job,actor,report)
                VALUES (:event,:version,:job,:actor,CAST(:report AS jsonb))
                ON CONFLICT DO NOTHING RETURNING true
            """), self.key | dict(job=job, actor=DESIGN.routes[job],
                                  report=json.dumps([mask_nested(report)]) if report else None)))

    def remaining(self, actor):
        with self.engine.connect() as conn:
            return list(conn.scalars(text("""
                SELECT job FROM design_a.dispatch WHERE event_id=:event AND version=:version
                  AND actor=:actor AND status='open' ORDER BY job
            """), self.key | dict(actor=actor)))

    def _mark(self, conn, job, status, report=None):
        # 보류 뒤 카드도 남길 수 있어요. 보류나 실패를 단순 완료로 덮지 않아요.
        conn.execute(text("""
            UPDATE design_a.dispatch SET status=CASE
                WHEN status='failed' OR :status='failed' THEN 'failed'
                WHEN status='held' OR :status='held' THEN 'held'
                ELSE coalesce(:status,status) END,
                report=CASE WHEN CAST(:report AS jsonb) IS NULL THEN report
                    ELSE coalesce(report,'[]') || CAST(:report AS jsonb) END
            WHERE event_id=:event AND version=:version AND job=:job AND actor=:actor RETURNING job
        """), self.key | dict(job=job, actor=DESIGN.routes[job], status=status,
                              report=json.dumps([report]) if report else None)).scalar_one()

    def card(self, job, trace, scope, kind, draft, child=None):
        card = dict(event_id=self.key["event"], version=self.key["version"], kind=kind, status="pending",
                    request_id=scope.request_id, classroom_id=scope.classroom_id, child_id=child or scope.child_id,
                    draft=mask_nested(draft))
        with self.engine.begin() as conn:
            inserted = conn.scalar(text("""
                INSERT INTO design_a.cards (org_id,event_id,version,kind,request_id,classroom_id,child_id,
                                            guardian_id,draft,created_at,updated_at)
                VALUES (:org,:event_id,:version,:kind,:request_id,:classroom_id,:child_id,
                        :parent,CAST(:draft AS jsonb),:now,:now)
                ON CONFLICT DO NOTHING RETURNING id
            """), dict(card, org=scope.org_id, parent=scope.guardian_id, now=scope.now,
                       draft=json.dumps(card["draft"], default=str)))
            if not inserted:
                return {"already_exists": True, "message": "이미 있음"}
            self._mark(conn, job, "done")
        trace.cards.append(card)
        return card

    def hold(self, job, trace, reason, evidence=(), *, failed=False):
        entry = mask_nested(dict(event_id=self.key["event"], reason=reason))
        if evidence:
            entry["evidence"] = mask_nested(list(evidence))
        with self.engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO design_a.holds (event_id,version,actor,job,reason,evidence)
                VALUES (:event,:version,:actor,:job,:reason,CAST(:evidence AS jsonb))
            """), self.key | dict(actor=trace.actor, job=job, reason=entry["reason"],
                                  evidence=json.dumps(entry.get("evidence", []), default=str)))
            if trace.actor != "supervisor":
                self._mark(conn, job, "failed" if failed else "held")
        trace.holds.append(entry)
        return {"held": True}

    def report(self, job, trace, reason, needed):
        entry = mask_nested({"event_id": self.key["event"], "from": trace.actor, "reason": reason, "needed": needed})
        with self.engine.begin() as conn:
            self._mark(conn, job, "escalated" if needed == "human" else None, entry)
        trace.reports.append(entry)
        return {"reported": True}
