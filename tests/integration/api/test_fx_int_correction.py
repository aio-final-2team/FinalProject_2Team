"""[TEST] H7 지목 정정은 처음 담임 확인 카드에 현재 담당과 후보를 연결한다."""

from uuid import UUID

from sqlalchemy import text

from app.core.db import transaction
from app.mock import seed, store
from app.modules.orchestration import entry
from tests.integration.api.helpers import BASE
from tests.integration.api.test_fx_cns_correction import reports, send, start
from tests.integration.api.test_requests import request_backend as request_backend
from tests.integration.db.test_consultations import future_day


def test_correction_reuses_confirmation_for_current_teacher(
    request_backend, client, parent, teacher, teacher_other, director, monkeypatch,
):
    rid = start(client, parent, monkeypatch)
    if request_backend == "db":
        assert entry.run_source("request", rid)
    initial = client.get(BASE + "/cards?size=100", headers=teacher).json()["items"]
    confirmation, = [c for c in initial if c["request_id"] == rid and c["kind"] == "consult_slots"]
    report, = reports(client, director, rid)
    assert report["kind"] == "director_report"  # 담임 확인과 원장 보고는 각각 한 장이다.
    if request_backend == "mock":
        store.state().classroom_staff = [s for s in store.state().classroom_staff if s.user_id != seed.TEACHER]
        store.state().classroom_staff.append(store.ClassroomStaff(seed.CLASS_STAR, seed.TEACHER_OTHER))
    else:
        with transaction() as conn:
            conn.execute(text("UPDATE classroom_staff SET classroom_id=:sun WHERE user_id=:old"),
                         dict(sun=seed.CLASS_SUN, old=seed.TEACHER))
            conn.execute(text("UPDATE classroom_staff SET classroom_id=:star WHERE user_id=:new"),
                         dict(star=seed.CLASS_STAR, new=seed.TEACHER_OTHER))
    send(client, parent, rid, f"[TEST] 우리 아이 담임 선생님과 {future_day()} 오후 4시에 상담할게요.")
    if request_backend == "db":
        assert entry.run_source("request", rid)
    inbox = client.get(BASE + "/cards?size=100", headers=teacher_other).json()["items"]
    current, = [c for c in inbox if c["request_id"] == rid and c["kind"] == "consult_slots"]
    assert current["id"] == confirmation["id"]
    assert current["assignee"]["id"] == str(seed.TEACHER_OTHER)
    assert client.get(f"{BASE}/cards/{confirmation['id']}", headers=teacher).status_code in (403, 404)
    assert not reports(client, director, rid)
    detail = client.get(f"{BASE}/requests/{rid}", headers=parent).json()
    assert detail["request"]["status"] == "needs_info" and detail["consultation"]["slots"]
    assert detail["consultation"]["booking"] is None
    if request_backend == "mock":
        assert [c.id for c in store.cards_of(UUID(rid))] == [UUID(confirmation["id"])]
    else:
        with transaction() as conn:
            assert conn.scalar(text("SELECT count(*) FROM cards WHERE request_id=:rid AND kind='consult_slots'"),
                               dict(rid=rid)) == 1
            assert set(conn.scalars(text("SELECT teacher_id FROM consultation_slots WHERE card_id=:id"),
                                    dict(id=confirmation["id"]))) == {seed.TEACHER_OTHER}
