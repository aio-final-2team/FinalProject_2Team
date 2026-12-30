"""[TEST] 날을 못 읽은 부탁은 오늘로 확정하지 않고, 이어 쓴 글은 새 판으로 읽어요."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed
from app.modules.daily_notes import care_service
from app.modules.requests import care_read, commands, last_word
from tests.integration.db.test_care_day import TODAY, row, submit, decide
from tests.integration.db.test_care_read import BASE, Reader, login, agent as agent


def split(client, *, flags=None, parent="parent01", child=seed.CHILD):
    body = "[TEST] 1월 8일 행사 있어요? 하원은 이모가 가요"
    rid = submit(client, "inquiry", body, who=parent, child=child).json()["request"]["id"]
    with transaction() as conn:
        req = row(rid)
        msg = commands.messages(conn, req["org_id"], UUID(rid))[-1]
        item = dict(id=uuid4(), source_kind="request", source_id=rid, seq=1, work_type="pickup",
                    child_id=req["child_id"], classroom_id=req["classroom_id"], input_version=msg["id"],
                    evidence_start=body.index("하원"), evidence_end=len(body), trace_id=None, flags=flags or {})
        return commands.create_care_split(conn, req["org_id"], item)


@pytest.mark.parametrize("flags", [{}, {"leans_on": [(21, 7, 12)]}])
def test_2a_split_waits_for_a_day_even_without_leans_on(db_client, seeded_db, flags):
    rid = split(db_client, flags=flags)
    assert row(rid)["care_date"] is None
    assert row(rid)["care_detail"]["care_checks"] == ["date"]
    assert decide(db_client, str(rid), "confirm").status_code == 422


def test_2b_unclear_read_removes_provisional_today(db_client, seeded_db):
    rid = submit(db_client, "pickup", "[TEST] 조만간 이모가 가요").json()["request"]["id"]
    care_read.read_care(rid, Reader({"care_date": "unclear", "pickup_relation": "이모"}))
    assert row(rid)["care_date"] is None
    assert decide(db_client, rid, "confirm").status_code == 422


def test_2c_sibling_copy_keeps_an_unknown_day(db_client, seeded_db):
    rid = split(db_client, flags={"leans_on": [(21, 7, 12)]},
                parent="parent02", child=UUID(str(seed.demo_id("503"))))
    with transaction() as conn:
        source = row(rid)
        copy = care_read.copy_to_sibling(conn, source, source["care_detail"], seed.CHILD_OTHER)
    saved = row(copy["id"])
    assert saved["care_date"] is None
    assert "date" in saved["care_detail"]["care_checks"]


def test_3a_followup_reads_a_screen_picked_day_again(db_client, seeded_db, monkeypatch):
    """날짜를 누른 첫 글은 보호하고, 그 뒤의 '8일로 바꿀게요'만 다시 읽어요."""
    rid = submit(db_client, "pickup", "[TEST] 이모가 가요", care_date=str(TODAY())).json()["request"]["id"]
    req = row(rid)
    asked = []
    monkeypatch.setenv("LLM_MODEL_SUPERVISOR", "[TEST]")
    monkeypatch.setattr(care_read, "reading_about", lambda *_: (["하늘"], None))
    monkeypatch.setattr(care_read, "requester_days", lambda *_: [])
    monkeypatch.setattr(care_read, "propose", lambda kind, body, fields, *a, **kw: asked.append(fields) or {})
    snapshot = (1, "received", req["care_detail"], "[TEST] 8일로 바꿀게요", req["created_at"], False, False)
    care_service._proposal("pickup", snapshot, req)
    assert care_read.DATE_FIELD in asked[0]


def test_3b_last_word_accepts_an_unknown_day():
    model = Reader({"differs": False})
    assert last_word.differs("pickup", "[TEST] 이모 김영희가 가요", {}, {}, model,
                             sent=TODAY(), day=None) is False


def test_2d_unknown_date_is_not_material_for_todays_note(db_client, seeded_db):
    from app.modules.requests import ports
    from app.modules.daily_notes.notes import care_day
    from app.modules.orchestration.interfaces import Scope
    rid = split(db_client, flags={"leans_on": [(21, 7, 12)]})
    req = row(rid)
    assert care_day(req) is None
    scope = Scope(req['org_id'], req['classroom_id'], seed.TEACHER, TODAY(), child_id=req['child_id'])
    with transaction() as conn:
        assert rid not in {r['id'] for r in ports.care_requests(conn, req['org_id'], scope, TODAY())}


def test_a_split_can_resolve_no_day_as_today_or_the_day_from_its_context(db_client, seeded_db):
    for answer, expected in [('none', TODAY()), (str(TODAY()+timedelta(days=8)), TODAY()+timedelta(days=8))]:
        rid=split(db_client)
        class Reading(Reader):
            def json(self, system, user):
                import json
                data=json.loads(user)
                assert '1월 8일 행사' in data['date_context']
                assert '하원은 이모가 가요' in data['body']
                return super().json(system,user)
        assert care_read.read_care(rid,Reading({'care_date':answer}))
        assert row(rid)['care_date']==expected
        detail=row(rid)['care_detail']
        assert not detail['split_date_unclear'] and 'date' not in detail['care_checks']
        assert 'date_context' not in detail and 'date_read_pending' not in detail


@pytest.mark.parametrize('confirmed',[False,True])
def test_followup_changes_the_saved_day_and_cancellation_still_wins(db_client,seeded_db,agent,confirmed):
    from app.modules.orchestration.interfaces import Incident,Scope,WorkItem
    from app.modules.orchestration import store
    from tests.integration.db.test_a_dispatch_store import assign,deadline
    from tests.integration.db.test_fx_note_claim_guard import review
    rid=submit(db_client,'medication','[TEST] 시럽 5ml 점심',care_date=str(TODAY()),
               medication_name='시럽',medication_dose='5ml',medication_time='점심').json()['request']['id']
    if confirmed:
        assert decide(db_client,rid,'confirm').status_code==200
    sent=db_client.post(f'{BASE}/requests/{rid}/messages',headers=login(db_client,'parent01'),
                       json={'client_message_id':str(uuid4()),'body':'[TEST] 8일로 바꿀게요'})
    assert sent.status_code<300,sent.text
    req=row(rid)
    with seeded_db.begin() as conn:
        version=conn.scalar(text('SELECT max(id) FROM request_messages WHERE request_id=:id'),{'id':rid})
        scope=Scope(seed.ORG,req['classroom_id'],seed.PARENT,TODAY(),seed.TEACHER,seed.CHILD,seed.PARENT)
        event=Incident(seed.ORG,UUID(rid),'request',UUID(rid),version,'medication',scope,'[TEST]')
        item=WorkItem(1,'medication')
        key,=assign(conn,event,item)
        claim=store.claim(conn,seed.ORG,key,deadline(conn))
    agent.answer={'care_date':str(TODAY()+timedelta(days=8))}
    review(seeded_db,event,replace(item,claim=claim))
    assert row(rid)['care_date']==TODAY()+timedelta(days=8)
    cancelled=db_client.post(f'{BASE}/requests/{rid}/cancel',headers=login(db_client,'parent01'))
    assert cancelled.status_code==200,cancelled.text
    agent.answer={'care_date':str(TODAY()+timedelta(days=9))}
    review(seeded_db,event,replace(item,claim=claim))
    assert row(rid)['status']=='rejected' and row(rid)['care_date']==TODAY()+timedelta(days=8)


def test_a_hand_picked_day_clears_the_unknown_state_in_the_same_response(db_client,seeded_db):
    rid=split(db_client)
    parent=login(db_client,'parent01')
    current=db_client.get(f'{BASE}/requests/{rid}',headers=parent).json()['care']
    res=db_client.patch(f'{BASE}/requests/{rid}/care',headers=parent,
                        json={'version':current['version'],'care_date':str(TODAY()+timedelta(days=8))})
    assert res.status_code==200,res.text
    assert res.json()['care']['care_date']==str(TODAY()+timedelta(days=8))
    assert res.json()['care']['date_unclear'] is False
    assert not ({'split_date_unclear','date_read_pending','date_context'} & row(rid)['care_detail'].keys())
