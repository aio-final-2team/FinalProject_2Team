"""[TEST] 한 글에 부탁한 약이 둘 이상이면 약마다 요청이 하나씩 생기고, 여러 날이면 날마다 생겨요."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from app.mock import seed
from tests.integration.api.test_care_requests import decide
from tests.integration.db.test_care_day import BASE, TODAY, login, row, submit
from tests.integration.db.test_care_read import agent as agent, listed, run_note

TEXT = "[TEST] 오후 2시에 감기시럽 3ml, 점심 먹고 가루약 1포 먹여 주세요"
SYRUP = dict(medication_name="감기시럽", medication_dose="3ml", medication_time="14:00")
POWDER = dict(medication_name="가루약", medication_dose="1포", medication_time="점심 먹고")


def day(n):
    return str(TODAY() + timedelta(days=n))


def send(client, meds=(SYRUP, POWDER), **fields):
    sent = submit(client, "medication", TEXT, medications=list(meds), **fields)
    assert sent.status_code in (200, 202), sent.text
    return sent.json()["request"]["id"]


def seen(client, rid):
    return client.get(f"{BASE}/requests/{rid}", headers=login(client, "parent01")).json()


def med(rid):
    detail = row(rid)["care_detail"]
    return {key: detail[key] for key in SYRUP}


def test_each_medicine_gets_its_own_request(db_client, seeded_db):
    rid = send(db_client, care_date=day(0), client_request_id="test-meds-0001")
    other, = seen(db_client, rid)["linked"]
    assert (other["why"], other["care_date"]) == ("med", day(0))
    assert (med(rid), med(other["id"])) == (SYRUP, POWDER)
    assert (row(rid)["title"], row(other["id"])["title"]) == ("감기시럽 · 3ml · 14:00", "가루약 · 1포 · 점심 먹고")  # 목록에서 두 줄이 같은 글로 보이지 않아요
    assert send(db_client, care_date=day(0), client_request_id="test-meds-0001") == rid and len(seen(db_client, rid)["linked"]) == 1
    with seeded_db.connect() as conn:  # 담임 알림은 하나예요
        assert conn.scalar(text("SELECT count(*) FROM notifications WHERE request_id=ANY(CAST(:ids AS uuid[]))"), {"ids": [rid, other["id"]]}) == 1


def test_one_medicine_given_does_not_close_the_other(db_client, seeded_db):
    rid = send(db_client, care_date=day(0))
    other = seen(db_client, rid)["linked"][0]["id"]
    teacher = login(db_client, "teacher01")
    for decision in ("confirm", "complete"):
        assert decide(db_client, teacher, rid, decision).status_code == 200
    assert listed(db_client, rid)["status"] == "completed" and listed(db_client, other)["status"] == "received"


def test_medicines_over_days_link_the_same_medicine_and_the_same_day(db_client, seeded_db):
    rid = send(db_client, care_dates=[day(0), day(1), day(3)])
    links = [(x["why"], x["care_date"], med(x["id"])["medication_name"]) for x in seen(db_client, rid)["linked"]]
    assert sorted(links) == sorted([("med", day(0), "가루약"), ("day", day(1), "감기시럽"), ("day", day(3), "감기시럽")])
    with seeded_db.connect() as conn:
        made = conn.execute(text("SELECT care_date,care_detail->>'medication_name' FROM requests WHERE body=:b"), {"b": TEXT}).all()
    assert len(made) == len(set(made)) == 6


def test_a_medicine_moves_to_a_day_only_the_other_medicine_has(db_client, seeded_db):
    """같은 부탁이 있는 날로는 못 옮기지만, 다른 약이 있는 날로는 옮겨요."""
    rid = send(db_client, care_dates=[day(0), day(1)])
    other = next(x["id"] for x in seen(db_client, rid)["linked"] if x["why"] == "med")
    parent = login(db_client, "parent01")
    assert db_client.post(f"{BASE}/requests/{other}/cancel", headers=parent).status_code == 200

    def move(target, to):
        return db_client.patch(f"{BASE}/requests/{target}/care", headers=parent, json={"version": 1, "care_date": to}).status_code
    assert move(rid, day(1)) == 422 and move(rid, day(2)) == 200
    later = next(x["id"] for x in seen(db_client, other)["linked"] if x["why"] == "day")
    assert move(later, day(2)) == 200


def test_a_split_medicine_is_not_read_again_from_the_shared_text(db_client, agent):
    """빈 칸이 있어도 같은 글에서 다시 읽지 않아요. 가루약에 감기시럽의 양이 붙지 않게요."""
    rid = send(db_client, (SYRUP, dict(medication_name="가루약")), care_date=day(0))
    other = seen(db_client, rid)["linked"][0]["id"]
    agent.answer = {"medication_name": "감기시럽", "medication_dose": "3ml", "medication_time": "오후 2시", "many_medications": True}
    for target in (rid, other):
        run_note(target)
    line = listed(db_client, other)
    assert (line["medication_name"], line["medication_dose"], line["care_checks"]) == ("가루약", None, ["one_of_meds"])
    assert listed(db_client, rid)["care_checks"] == ["one_of_meds"]


def test_same_time_medicines_stand_next_to_each_other(db_client, seeded_db):
    """먹일 때가 같은 약 둘 사이에 다른 요청이 끼지 않아요(받은 순서로 놓은 교사 목록)."""
    before = submit(db_client, "medication", "[TEST] 기침약", medication_name="기침약", medication_time="점심 먹고").json()["request"]["id"]
    rid = send(db_client, ({**SYRUP, "medication_time": "점심 먹고"}, POWDER), care_date=day(0))
    after = submit(db_client, "medication", "[TEST] 콧물약", medication_name="콧물약", medication_time="점심 먹고").json()["request"]["id"]
    pair = {rid, seen(db_client, rid)["linked"][0]["id"]}
    items = db_client.get(BASE + "/care-requests?size=100&sort=-created_at", headers=login(db_client, "teacher01")).json()["items"]
    order = [i["id"] for i in items if i["id"] in pair | {before, after}]
    assert order[0] == after and set(order[1:3]) == pair and order[3] == before


def test_siblings_get_each_medicine_with_its_own_dose(db_client, seeded_db, agent):
    noeul, bada = UUID(str(seed.demo_id("503"))), seed.CHILD_OTHER
    from tests.integration.db.test_a_reply import run_all
    body = "[TEST] 노을이랑 바다 둘 다 감기시럽 3ml, 가루약 1포 먹여 주세요"
    rid = submit(db_client, "medication", body, who="parent02", child=noeul, medications=[SYRUP, POWDER], care_date=day(0)).json()["request"]["id"]

    def answer(system, user):
        if "for_children" not in system:
            return dict(risk_level="normal", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None, items=[
                dict(risk_level="normal", urgency="normal", intent="ask", child_info=None, out_of_scope_kind=None, work_type="medication", quote=body)])
        return dict(for_children=["노을", "바다"], other_child=False, many_medications=True)
    run_all(seeded_db, UUID(rid), SimpleNamespace(json=answer))
    with seeded_db.connect() as conn:
        made = conn.execute(text("SELECT care_detail FROM requests WHERE child_id=:c AND body=:b"), dict(c=bada, b=body)).scalars().all()
    assert sorted((d["medication_name"], d["medication_dose"], d["care_checks"]) for d in made) == [("가루약", "1포", ["one_of_meds", "sibling"]), ("감기시럽", "3ml", ["one_of_meds", "sibling"])]


@pytest.mark.parametrize("bad", [
    dict(medications=[SYRUP, {}]), dict(medications=[SYRUP, POWDER], medication_name="감기시럽"), dict(medications=[SYRUP] * 6),
    dict(medications=[SYRUP] * 5, care_dates=[str(TODAY() + timedelta(days=n)) for n in range(13)])])
def test_wrong_shapes_are_refused_as_a_whole(db_client, seeded_db, bad):
    assert submit(db_client, "medication", TEXT, **bad).status_code == 422
    with seeded_db.connect() as conn:
        assert not conn.scalar(text("SELECT count(*) FROM requests WHERE body=:b"), {"b": TEXT})
