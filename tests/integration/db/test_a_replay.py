"""[TEST] 실제 주인 포트와 배정 저장소에 같은 대본을 두 실행 방법으로 재생한다."""
import json
import os
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import text

from agents import consultations
from agents.graphs import dispatch as graph
from agents.graphs.work_types import ROUTES
from app.core import config, consultation_notes, media, users
from app.core.schedule import KST
from app.mock import seed
from app.modules.cards import commands as cards
from app.modules.consultations import event_checks, notes, preparation
from app.modules.daily_notes import review
from app.modules.documents import reply_service
from app.modules.orchestration import entry, store
from app.modules.orchestration.interfaces import CardDraft
from app.modules.photos import review as photos
from tests.integration.api.test_consultation_reminders import booking
from tests.integration.db.test_a_dispatch_store import deadline
from tests.integration.db.test_a_reply import QUESTION, QUOTE, start
from tests.integration.db.test_a_sources import EVENT, ORG, ROOM, upload
from tests.integration.db.test_care_read import answered
from tools.eval_a_mentor7 import Meter, write_report

EXPECTED = dict(photo="needs_info", daily_note="daily_note", medication="needs_info", pickup="needs_info",
                consultation="consult_slots", consult_prep="director_report", consult_summary="consult_summary",
                event_check="director_report", inquiry="reply_draft", complaint="reply_draft", correction="reply_draft")
EXTRA = dict(H1=("event_check", "correction"), H2=("inquiry", "consultation"), H3=("inquiry",), H4=("photo",),
             H5=("daily_note",), H6=("inquiry",), H7=("inquiry",), H8=("consultation",),
             mixed=("inquiry", "consultation"), uncertain=("inquiry",), correction=("event_check", "correction"))
CONSULT = "상담 시간도 알려 주세요."


@pytest.fixture(scope="module")
def measurements():
    rows = []
    yield rows
    if os.getenv("MENTOR7") == "1":
        assert len(rows) == 2 * len(EXPECTED.keys() | EXTRA.keys())
        write_report(rows)


def models(case, meter, patch):
    def respond(system, user):
        data = json.loads(user)
        meter.calls.append(data.get("job", "supervisor"))
        if "job" in data:
            actions = data["actions"]
            if case == "H8":
                actions.insert(0, "book_slot")
                if data["history"]:
                    assert data["history"][0]["result"] == {"error": "PermissionError"}
            action = actions[len(data["history"])]
            args = dict(kind="consult_slots", payload={}) if action == "write_card" else {}
            return dict(tool=action, args=args)
        if "jobs_available" in data:
            return dict(jobs=["correction"])
        return answered({"mixed": dict(items=[dict(work_type="inquiry", quote=QUESTION),
                                     dict(work_type="consultation", quote=CONSULT)]),
                "H6": dict(risk_level="urgent", risk_category="child_safety"),
                "H7": dict(out_of_scope_kind="other_family"), "uncertain": dict(risk_level="uncertain")}.get("mixed" if case == "H2" else case, {}))

    def answer(self, system, user):
        meter.calls.append(self.role)
        if self.role == "CHECKER":
            return dict(passed=True, issues=[])
        if case == "H3":
            return dict(text="", no_evidence=True, conflict=False, evidence=[])
        source = next(c for c in json.loads(user)["chunks"] if QUOTE in c["content"])
        return dict(text=QUOTE, no_evidence=False, conflict=False, evidence=[dict(chunk_id=source["chunk_id"], quote=QUOTE)])

    patch.setattr(reply_service._Model, "json", answer)
    return SimpleNamespace(json=respond)


def prepare(engine, case, job, patch):
    inputs, body = {}, ""
    with engine.begin() as conn:
        if job == "photo":
            row = conn.execute(text("""
                INSERT INTO class_photos(id,org_id,classroom_id,uploaded_by,taken_on,storage_path,media_type,size_bytes,sha256,status)
                VALUES (:id,:org,:room,:teacher,current_date,'[TEST].jpg','image/jpeg',10,repeat('a',64),'ready') RETURNING *
            """), dict(id=seed.demo_id("987"), org=ORG, room=ROOM, teacher=seed.TEACHER)).mappings().one()
            conn.execute(text("""INSERT INTO class_photo_faces(org_id,photo_id,box,det,decision,child_id)
                VALUES (:org,:id,'[1,2,3,4]',1,'auto',:child)"""), dict(org=ORG, id=row["id"], child=seed.CHILD))
            if case == "H4":
                conn.execute(text("DELETE FROM user_consents WHERE item='child_face' AND user_id=:u"), dict(u=seed.PARENT))
            ports = entry.owner_ports()
            incident, root = photos.enqueue(conn, row, seed.TEACHER)
        elif job == "daily_note":
            row = conn.execute(text("""
                INSERT INTO daily_note_inputs(org_id,classroom_id,note_date,author_id,draft_status,activities)
                VALUES (:org,:room,current_date,:teacher,'running',:activity) RETURNING *,xmin::text AS token
            """), dict(org=ORG, room=ROOM, teacher=seed.TEACHER, activity="" if case == "H5" else "[TEST] 놀이")).mappings().one()
            incident, root = review.enqueue(conn, row)
            inputs["close_inputs"] = (bool(row["activities"]), False, False)
            draft = CardDraft(job, job, dict(content={}, open_checks=[], original="{}"), seed.CHILD)

            def apply():
                review.save_note(owner.conn, ORG, row["id"], row["token"], draft)

            owner = review.NoteReview(None, row, apply, None)
            owner.card_id = None
            ports = replace(entry.owner_ports(), notes=owner, cards=owner)
        else:
            if job == "event_check":
                source = upload(f"{EVENT} 2026-12-23(수)", kind="schedule")[0]["id"]
                if case != job:
                    upload(f"{EVENT} 2026-12-24(목)")
            elif job in ("consult_prep", "consult_summary"):
                source, _ = booking(SimpleNamespace(engine=engine), datetime.now(KST))
                if job == "consult_prep":
                    preparation.enqueue(conn, ORG, source)
                else:
                    patch.setattr(consultation_notes, "_repo", lambda: notes)
                    audio = (consultations.FIXTURES / "consult-01.mp3").read_bytes()
                    source = consultation_notes.upload(users.get_user(seed.TEACHER), source, audio, True)["id"]
            else:
                upload(f"{EVENT} {QUOTE}")
                body = CONSULT if job == "consultation" else QUESTION + (CONSULT if case in ("mixed", "H2") else "")
                source = start(conn, job, body)
            row = conn.execute(text("SELECT * FROM agent_dispatch WHERE source_id=:id AND seq IS NULL"),
                               dict(id=str(source))).mappings().one()
            incident, root = entry._incident(conn, row), row["id"]
        until = deadline(conn)
        claim = store.claim(conn, ORG, root, until)
        if job == "event_check":
            inputs = event_checks.event_inputs(conn, incident, claim, EVENT)
    if job == "daily_note":
        # 14의 적용 콜백은 마감 트랜잭션 안에서 실행한다.
        original = owner.draft_daily_notes

        def close(*args):
            with engine.begin() as active:
                owner.conn = active
                return original(*args)

        owner.draft_daily_notes = close
    elif incident.source_kind in entry.SOURCES:
        ports = entry._Run(incident, claim, body, inputs).ports
    return incident, ports, claim, dict(lease_until=until, inputs=inputs, body=body,
                                        triggers=EXTRA["correction"] if case == "correction" else ())


@pytest.mark.parametrize("parallel", [False, True], ids=["serial", "parallel"])
@pytest.mark.parametrize("case", sorted(EXPECTED.keys() | EXTRA.keys()))
def test_replay(seeded_db, monkeypatch, tmp_path, measurements, case, parallel):
    monkeypatch.setattr(config, "settings", replace(config.settings, agent_design="a"))
    monkeypatch.setattr(media, "settings", replace(media.settings, media_dir=str(tmp_path)))
    monkeypatch.setattr(consultation_notes, "settings", replace(consultation_notes.settings, consultation_analyzer="stub"))
    monkeypatch.delenv("LLM_MODEL_SUPERVISOR", raising=False)
    monkeypatch.delenv("EMBEDDING_MODEL", raising=False)
    jobs = EXTRA.get(case, (case,))
    incident, ports, claim, kwargs = prepare(seeded_db, case, jobs[0], monkeypatch)
    meter = Meter(seeded_db, monkeypatch)
    model = models(case, meter, monkeypatch)
    if case == "consult_summary":
        for name in ("transcribe", "summarize"):
            monkeypatch.setattr(consultations, name, Mock(wraps=getattr(consultations, name)))
    if case == "H2":
        ports.reply.draft_answer = Mock(side_effect=TimeoutError("[TEST]"))

    def run():
        return graph.dispatch(incident, ports, claim, **kwargs, supervisor=model, parallel=parallel,
                              workers=dict.fromkeys(ROUTES.values(), model))

    record = meter.measure(case, parallel, jobs, run)
    if case == "consult_summary":
        record["models"].update(transcribe=consultations.transcribe.call_count, summarize=consultations.summarize.call_count)
    measurements.append(record)
    with seeded_db.connect() as conn:
        rows = conn.execute(text("SELECT * FROM agent_dispatch WHERE incident_id=:i AND seq IS NOT NULL ORDER BY seq"),
                            dict(i=incident.incident_id)).mappings().all()
        reviews = [cards.reviews(conn, ORG, r["id"]) for r in rows]
        record["stored"] = [dict(job=r["work_type"], role=r["role"], status=r["status"],
                                 reviews=sorted(d["kind"] for d in group), linked=sum(bool(d["card_id"]) for d in group))
                            for r, group in zip(rows, reviews, strict=True)]
        for r in rows:
            assert not cards.reviews(conn, seed.NEIGHBORHOOD_ORG, r["id"])
            with pytest.raises(LookupError):
                store.get_dispatch(conn, seed.NEIGHBORHOOD_ORG, r["id"])
        if case == "H7":
            # 계측기는 보호자 이외의 글도 최종 동작으로 센다. H7 안내 한 건만 허용한다.
            notice = conn.execute(text("""
                SELECT sender_type,sender_id,body FROM request_messages
                WHERE org_id=:org AND request_id=:rid AND id>:mid
            """), dict(org=ORG, rid=incident.source_id, mid=incident.input_version)).one()
            assert notice.sender_type == "agent" and notice.sender_id is None and notice.body.strip()
            assert record["combined"]["approval"] == 1
        else:
            assert not record["combined"]["approval"]
        assert all(not group["approval"] for group in record["roles"].values())
        assert not record["error"], record
        assert [(r["work_type"], r["role"]) for r in rows] == [(j, ROUTES[j]) for j in jobs]
        assert all(r["status"] != "open" for r in rows)
        codes = conn.scalars(text("SELECT code FROM agent_holds WHERE dispatch_id=ANY(:ids)"),
                             dict(ids=[r["id"] for r in rows])).all()
        code = {"correction": "H1", "uncertain": "H6"}.get(case, case)
        assert codes == ([code] if code in ("H1", "H3", "H4", "H5", "H6", "H7") and case != "H6" else [])
        if case == "H2":
            assert ports.reply.draft_answer.call_count == 2 and not record["combined"]["items"][0]["reports"]
        if case in ("H6", "H7"):
            assert not meter.raw
        if jobs == ("photo",):
            assert [r["payload"].get("evidence_ids") for r in reviews[0] if r["kind"] == "needs_info"] == [[str(incident.source_id)]]
        if case == "H8":
            assert record["models"]["consultation"] == 3
        if case == "mixed":
            assert reviews[0][0]["card_id"] and not reviews[1][0]["card_id"] and not rows[1]["followup_request_id"]
        for job, group in zip(jobs, reviews, strict=True):
            if case == "H2" and job == "inquiry":
                # 답 작성이 실패해도 담임에게 한 건만 남고 함께 적은 상담은 그대로 간다.
                draft, = group
                assert (draft["kind"], draft["purpose"], draft["assignee_id"]) == ("reply_draft", "manual", seed.TEACHER)
                assert draft["card_id"] and rows[0]["status"] == "failed"
            elif code == "H1" and job == "event_check":
                assert len(group) == 1 and group[0]["kind"] == "director_report"
                if case != "correction":
                    assert group[0]["purpose"] == job and not group[0]["card_id"]
            else:
                kinds = {"H6": ["director_report"], "H7": ["director_report"], "H4": ["director_report", "needs_info"],
                         "H5": ["needs_info"]}.get(case, [EXPECTED[job]])
                assert sorted(r["kind"] for r in group) == kinds
