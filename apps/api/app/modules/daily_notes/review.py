"""마감 사건은 입력 ID와 교사 재생성 순번으로 식별한다. 검토에는 알림장 참조만 남긴다."""

import json
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from uuid import UUID, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Connection

from agents import dates
from agents.compare.design_a.ports import DATE, event_check
from agents.graphs.daily_note import NO_SUPPLIES, menu_row
from app.core import users
from app.core.errors import ApiError
from app.core.memory_rules import mask_child_names
from app.core.request_id import active_trace_id
from app.core.schedule import KST, next_school_day
from app.modules.accounts.onboarding import _roster_classroom
from app.modules.cards import commands
from app.modules.daily_notes.events import run_state
from app.modules.documents import ports as documents
from app.modules.documents.tools import MAX_QUERY
from app.modules.orchestration import store
from app.modules.orchestration.interfaces import CardDraft, Hold, HoldCode, Incident, RoleResult, WorkItem
from app.modules.orchestration.scope import build_scope


def active(conn, input_id):
    return store.started_design(conn, "daily_note", input_id) == "a"


def user_scope(conn, user, classroom_id, child_id=None):
    actor = users.get_user(user.id, conn)
    if not actor or not actor.is_active or actor.role != user.role or actor.org_id != user.org_id:
        raise ApiError(403, "FORBIDDEN_ROLE")
    return build_scope(conn, user.org_id, actor, classroom_id=classroom_id, child_id=child_id)


def close_scope(conn, user, room, child):
    if user.role != "teacher":
        raise ApiError(403, "FORBIDDEN_ROLE")
    _roster_classroom(conn, user, room)
    if child and not conn.scalar(text("""
        SELECT id FROM children WHERE id=:child AND org_id=:org AND classroom_id=:room AND withdrawn_at IS NULL FOR SHARE
    """), dict(child=child, org=user.org_id, room=room)):
        raise ApiError(404, "NOT_FOUND")
    return user_scope(conn, user, room, child)


def enqueue(conn, entry, version=1):
    org, key = entry["org_id"], entry["id"]
    teacher = users.get_user(entry["author_id"], conn)
    if not teacher or teacher.role != "teacher":
        raise PermissionError("담임을 확인해 주세요")
    child = entry.get("child_id")
    if "child_id" not in entry and not entry.get("activities"):
        child = conn.scalar(text("""
            SELECT child_id FROM agent_dispatch WHERE org_id=:org AND incident_id=:id
              AND source_kind='daily_note' AND seq IS NULL ORDER BY input_version DESC LIMIT 1
        """), dict(org=org, id=key))
    scope = build_scope(conn, org, teacher, classroom_id=entry["classroom_id"], child_id=child)
    event = Incident(org, key, "daily_note", key, version, None, scope, active_trace_id.get() or str(key))
    return event, store.enqueue(conn, org, event)


def create_batch(conn, entry):
    event, key = enqueue(conn, entry)
    # shortcut: 09가 분류 전 묶음 생성 명령을 공개하면 내부 생성 함수 대신 사용한다.
    item = dict(store.get_dispatch(conn, event.org_id, key), work_type="daily_note")
    commands._create(conn, event.org_id, item, None, dict(status="pending", assignee_id=entry["author_id"]),
                     CardDraft("daily_note", "daily_note", {}))


def batch(conn, input_id):
    if active(conn, input_id):
        org, key = conn.execute(text("""
            SELECT org_id,card_id FROM events WHERE action='tool_called' AND card_id IS NOT NULL
              AND detail->>'incident_id'=:id ORDER BY id DESC LIMIT 1
        """), dict(id=str(input_id))).one()
    else:
        org, key = conn.execute(text("""
            SELECT org_id,id FROM cards WHERE subject_type='daily_note_batch' AND subject_id=:id
        """), dict(id=input_id)).one()
    card = commands.get_card(conn, org, key, lock=True)
    if card["subject_type"] != "daily_note_batch" or str(card["subject_id"]) != str(input_id):
        raise ValueError("마감 입력과 카드가 달라요")
    return card


def release_supplies(conn, user, input_id):
    version = run_state(conn, input_id)["input_version"]
    holds = conn.scalars(text("""
        SELECT h.id FROM agent_dispatch d JOIN agent_holds h ON (h.org_id,h.dispatch_id)=(d.org_id,d.id)
        WHERE d.org_id=:org AND d.incident_id=:input AND d.input_version=:version
          AND d.source_kind='daily_note' AND d.work_type='daily_note'
          AND h.code IN (:date, :gap) AND h.released_at IS NULL ORDER BY d.id,h.id
    """), dict(org=user.org_id, input=input_id, version=version, date=HoldCode.DATE_CONFLICT, gap=HoldCode.ANSWER_GAP))
    for hold_id in holds:
        store.release_hold(conn, user.org_id, hold_id, user.id, reason="supplies_checked")


def update_batch(conn, card, **fields):
    draft = {**card["draft"], **fields}
    commands.update_card(conn, card["org_id"], card["id"], card["version"], {"draft": draft})


def menu(conn, scope, day):
    # 검색 순위로 자르지 않고 해당 일자의 행이 있는 학부모 공개 식단을 먼저 고른다.
    chunks = {}
    for row in documents._chunks(conn, scope.org_id, replace(scope, today=day), ["menu"]):
        chunks.setdefault(row["document_id"], []).append(row["content"])
    candidates = {}
    for key, lines in chunks.items():
        doc = documents.document_row(conn, scope.org_id, key)
        if not doc or doc["visibility"] not in ("parents", "all") or (doc["effective_from"] or day) > day:
            continue
        body = "\n".join(lines)
        rank = (menu_row(body, str(day)) is not None, doc["effective_from"] or date.min, doc["created_at"], key)
        candidates[rank] = dict(document_id=key, title=doc["title"], text=body)
    return candidates[max(candidates)] if candidates else None


def supplies_check(conn, scope, day, supplies):
    def lookup(query):
        rows = [r for r in documents._chunks(conn, scope.org_id, scope, ["notice", "schedule"])
                if (doc := documents.document_row(conn, scope.org_id, r["document_id"]))
                and doc["visibility"] in ("parents", "all")]
        ranked = documents.rank_chunks(rows, query, day, len(rows))
        selected = {r["chunk_id"] for r in ranked if r["score"] == ranked[0]["score"]}
        return [dict(r, id=r["chunk_id"]) for r in rows if r["chunk_id"] in selected]
    return teacher_supplies_check(day, supplies, lookup)


# 준비물 문장에 흔히 붙는 부탁 말·흔한 명사는 같은 행사인지 가르는 데 쓰지 않아요.
SUPPLY_COMMON = frozenset({"주세", "보내", "가져", "가져와", "챙겨", "챙겨와", "준비", "준비해", "넣어", "입혀", "신겨",
                           "부탁", "이름", "행사", "활동", "준비물", "오늘", "내일"})
# 한 줄에 "12/18(금) 재롱잔치를 합니다. 흰 양말을 챙깁니다."처럼 여러 문장이 있으면 날짜가 든 문장만 행사 문장이에요.
SENTENCE_END = re.compile(r"(?<=[가-힣)])[.!?]\s+")


def teacher_supplies_check(day, supplies, lookup):
    """교사 원문을 보존하고 대조할 문서와 날짜가 부딪힐 때만 확인해요."""
    if supplies.strip() in NO_SUPPLIES:
        return None
    for line in supplies.splitlines():
        if not line.strip():
            continue
        query = dates.RELATIVE.sub("", DATE.sub("", line)).strip()
        if not query or len(query) > MAX_QUERY:
            continue
        rows = lookup(query)
        checks = [event_check([dict(row, content=part)], " ".join(shared), day)
                  for row in rows for text_line in row["content"].splitlines()
                  for part in SENTENCE_END.split(text_line)
                  if (shared := [word for word in documents.query_terms(query)
                                 if word not in SUPPLY_COMMON and word in part])]
        facts = {key: [fact for check in checks for fact in check[key]] for key in ("facts", "conflicts")}
        given = event_check([dict(id=0, source="daily_note", note_date=day, content=line)], query, day)
        expected = {f["date"] for f in given["facts"]}
        actual = {f["date"] for f in facts["facts"]}
        if not actual and not facts["conflicts"]:
            continue
        # 날짜를 쓴 문장은 같은 행사 줄 중 그 날짜가 있으면 맞아요. 날짜가 없으면 행사 날짜가 하나여야 해요.
        if facts["conflicts"] or given["conflicts"] or (not expected & actual if expected else len(actual) != 1):
            return Hold(HoldCode.DATE_CONFLICT, "준비물 행사 날짜와 요일을 확인해 주세요.",
                        tuple(r["id"] for r in rows))
    return None


def supplies_lines(conn, scope, day, supplies, *, lock=False):
    """빈 입력은 다음 등원일의 확정 안내 원문으로 채우고 저장 때도 같은 조회를 쓴다."""
    if supplies.strip() in NO_SUPPLIES and supplies.strip():
        return [], None
    if supplies.strip():
        hold = supplies_check(conn, scope, day, supplies)
        return ([] if hold else [dict(
            key="supplies", label="준비물", value=supplies, source=dict(type="teacher_input"))]), hold
    following = next_attendance(day, documents.closed_spans(conn, scope.org_id))
    return notice_supplies(documents.note_materials(conn, scope.org_id, scope, following, lock=lock), following)


def next_attendance(day, closed=()):
    """다음 등원일이에요. 원 쉬는 날 판단은 schedule.school_day 하나만 써요."""
    return next_school_day(day, closed)


# 통신문 원문이 굵은 글씨 표시(**·__)를 달고 있어도 학부모 알림장에는 글자만 보여요. 날짜·요일 대조는 원문 줄 그대로 해요.
EMPHASIS = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")


def plain_line(line):
    return EMPHASIS.sub(r"\2", line)


def notice_supplies(materials, following):
    grouped = {}
    sources = [dict(row, id=row["chunk_id"]) for row in materials]
    for row in materials:
        if row["source"] == "notice":
            grouped.setdefault(row["document_id"], []).append(row)
    lines = []
    for key, chunks in grouped.items():
        selected, active = [], False
        for row in chunks:
            for line in row["content"].splitlines():
                if not line.strip() or line.lstrip().startswith("#") or line.strip() == row["document_title"]:
                    continue
                facts = event_check([dict(row, id=row["chunk_id"])], line, following)
                if facts["facts"] or facts["conflicts"]:
                    active = any(f["date"] == str(following) for f in facts["facts"])
                    if active:
                        checked = event_check(sources, DATE.sub("", line).strip(), following)
                        if checked["conflicts"]:
                            return [], Hold(HoldCode.DATE_CONFLICT, "준비물 행사 날짜와 요일을 확인해 주세요.",
                                            tuple(r["chunk_id"] for r in chunks))
                if active:
                    selected.append(plain_line(line.strip()))
        if selected:
            lines.append(dict(key="supplies", label="준비물", value="\n".join(selected),
                              source=dict(type="document", document_id=str(key), document_title=chunks[0]["document_title"])))
    return lines, None


def save_note(conn: Connection, org_id: UUID, input_id: UUID, run_token: str, draft: CardDraft) -> UUID:
    """입력 잠금 안에서 같은 실행·반만 허용하고 확인·발송·교사 편집본을 보존한다."""
    if draft.kind != "daily_note" or not draft.child_id:
        raise ValueError("아이별 알림장이 필요해요")
    data = draft.payload
    saved = conn.scalar(text("""
        INSERT INTO daily_notes (org_id,input_id,child_id,note_date,status,content,open_checks,ai_original)
        SELECT i.org_id,i.id,c.id,i.note_date,:status,CAST(:content AS jsonb),CAST(:checks AS jsonb),CAST(:original AS jsonb)
        FROM daily_note_inputs i JOIN children c ON (c.org_id,c.classroom_id)=(i.org_id,i.classroom_id)
        WHERE i.org_id=:org AND i.id=:input AND i.xmin::text=:token AND i.draft_status='running' AND c.id=:child
        FOR UPDATE OF i
        ON CONFLICT (child_id,note_date) DO UPDATE SET content=EXCLUDED.content,ai_original=EXCLUDED.ai_original,
            open_checks=EXCLUDED.open_checks,status=EXCLUDED.status,version=daily_notes.version+1
        WHERE daily_notes.input_id=EXCLUDED.input_id AND daily_notes.status IN ('draft','needs_check')
          AND NOT EXISTS (SELECT FROM events WHERE daily_note_id=daily_notes.id AND action='daily_note_edited')
        RETURNING id
    """), dict(org=org_id, input=input_id, child=draft.child_id, token=run_token,
               status="needs_check" if data["open_checks"] else "draft", content=json.dumps(data["content"]),
               checks=json.dumps(data["open_checks"]), original=data["original"]))
    if not saved:
        raise ValueError("실행 또는 알림장 상태가 바뀌었어요")
    return saved


class NoteReview:
    """작성기는 잠금 밖에서 실행한다. 감독은 같은 트랜잭션에서 검증된 결과만 적용한다."""

    save_note = staticmethod(save_note)

    def __init__(self, conn, entry, apply, hold):
        self.conn, self.entry, self.apply, self.hold = conn, entry, apply, hold

    def draft_daily_notes(self, incident: Incident, item: WorkItem, supplies: str = "") -> RoleResult:
        if (item.work_type != "daily_note" or incident.source_kind != "daily_note" or supplies
                or incident.source_id != self.entry["id"] or incident.org_id != self.entry["org_id"]
                or incident.scope.teacher_id != self.entry["author_id"] or incident.scope.guardian_id):
            raise PermissionError("마감 대상이 달라요")
        if self.apply is None:
            return RoleResult(item, holds=(self.hold,))
        with self.conn.begin_nested():
            self.apply()
            refs = tuple(CardDraft("daily_note", "daily_note", {}, child, note) for child, note in self.conn.execute(
                text("""SELECT child_id,id FROM daily_notes WHERE input_id=:id AND org_id=:org
                     AND (CAST(:child AS uuid) IS NULL OR child_id=:child) ORDER BY child_id"""),
                dict(id=incident.source_id, org=incident.org_id, child=incident.scope.child_id)))
        return RoleResult(item, refs, (self.hold,) if self.hold else ())

    def save_review(self, conn, org_id, dispatch_id, draft, *, card_id=None):
        if draft.kind == "needs_info":
            draft = replace(draft, payload={"text": "오늘 활동이나 관찰 기록을 확인하고 추가해 주세요."})
        # 일반 요청과 달리 모든 아이가 한 반 묶음 카드를 공유한다.
        if draft.kind == "daily_note":
            if self.card_id is None:
                self.card_id = commands.save_card(conn, org_id, dispatch_id, draft)
            card_id = self.card_id
        return commands.save_review(conn, org_id, dispatch_id, draft, card_id=card_id)

    def finish(self, version, inputs):
        from app.modules.orchestration import entry

        event, key = enqueue(self.conn, self.entry, version)
        until = datetime.now(KST) + entry.INTERVAL
        claim = store.claim(self.conn, event.org_id, key, until)
        if not claim:
            raise ValueError("이미 처리한 마감이에요")
        self.card_id = None
        result, = entry.run_claimed_review(self.conn, event, claim, lease_until=until, note_review=self,
                                           inputs={"close_inputs": inputs} if inputs is not None else None)
        if result.needs_info:
            return result.needs_info[0]
        if self.apply is not None and not result.cards:
            raise ValueError("저장된 알림장이 없어요")


def failed(conn, entry, reason):
    """교사 재시도 때 지난 판이 다시 선점되지 않도록 해당 업무를 보류한다."""
    version = run_state(conn, entry["id"])["input_version"]
    NoteReview(conn, entry, None, Hold(HoldCode.TOOL_FAILURE, reason)).finish(version, None)


def propose(conn, target, key, body):
    """입력 잠금 안에서 같은 발송판·활동을 건너뛰고 새 정정만 반 배정에 추가한다."""
    org, teacher, kind = target.org_id, target.teacher_id, "daily_note_revision"
    previous = conn.execute(text("""
        SELECT input_version,teacher_id FROM agent_dispatch WHERE org_id=:org AND source_kind=:kind
          AND source_id=:key AND seq IS NULL ORDER BY input_version DESC LIMIT 1
    """), dict(org=org, kind=kind, key=str(key))).first()
    version = previous.input_version + (previous.teacher_id != teacher) if previous else 1
    notes = conn.execute(text("""
        SELECT n.id,n.child_id,n.version,c.display_name FROM daily_notes n
        JOIN children c ON (c.id,c.org_id)=(n.child_id,n.org_id)
        WHERE n.org_id=:org AND n.input_id=:key AND n.status='sent' AND c.classroom_id=:room AND c.withdrawn_at IS NULL
          AND (CAST(:child AS uuid) IS NULL OR n.child_id=:child) AND NOT EXISTS (
              SELECT FROM daily_note_revisions v JOIN agent_reviews r ON r.id=v.review_id
              WHERE v.note_id=n.id AND v.version=n.version AND v.activities=:activity
                AND r.assignee_id=:teacher AND r.input_version=:version)
        ORDER BY n.id FOR SHARE OF n,c
    """), dict(org=org, key=key, room=target.classroom_id, child=target.child_id,
               activity=body.activities, teacher=teacher, version=version)).all()
    if not notes:
        return False
    if body.child_memos or body.supplies.strip():
        raise ApiError(422, "VALIDATION_FAILED")
    names = documents.other_child_names(conn, dict(org_id=org, child_id=target.child_id))
    own_name = notes[0].display_name if target.child_id else ""
    matched = []

    def collect(match):
        if match[0] not in matched:
            matched.append(match[0])
        return "○○"

    masked = mask_child_names(body.activities, names, protected=(own_name,) if own_name else (), replacement=collect)
    if masked != body.activities:
        quoted = ", ".join(f"'{name}'" for name in matched)
        raise ApiError(422, "VALIDATION_FAILED", f"다른 아이 이름과 같은 말이 있어요: {quoted}. 다른 말로 바꿔 적어 주세요.")
    event = Incident(org, uuid5(key, kind), kind, key, version, None, replace(target, child_id=None), str(key))
    root = store.enqueue(conn, org, event)
    if previous and previous.teacher_id == teacher:
        store.reopen_dispatch(conn, org, root)
    until = datetime.now(KST) + timedelta(minutes=5)
    claim = store.claim(conn, org, root, until)
    item = WorkItem(claim.attempt, "daily_note")
    work, = store.register_items(conn, org, claim, (item,))
    claim = store.claim(conn, org, work, until)
    for note in notes:
        draft = CardDraft("daily_note", kind, {}, note.child_id, note.id)
        rid = commands.save_review(conn, org, work, draft)
        conn.execute(text("""
            INSERT INTO daily_note_revisions(review_id,org_id,note_id,version,activities)
            VALUES (:review,:org,:note,:version,:activity)
        """), dict(review=rid, org=org, note=note.id, version=note.version, activity=body.activities))
    store.complete(conn, org, claim, RoleResult(item))
    return True
