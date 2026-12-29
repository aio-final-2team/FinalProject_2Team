"""넉 달 자료를 demo·film에만 넣어요. 저장소 루트에서 PYTHONPATH=apps/api python -m db.seeds.semester.

demo/documents와 film의 기본 시드가 먼저 필요해요. 기동·QA reset에서는 부르지 않아요.
"""
import json
from datetime import date, datetime
from time import perf_counter

from sqlalchemy import text

from app.core.qa_orgs import qa_id
from app.core.schedule import KST
from app.mock import seed
from db.seeds import history
from db.seeds.care_notes import seed_care_notes
from db.seeds.qa_orgs import INSERT_ORDER, copy_rows

DATA = history.DATA / "semester"
TABLES = ("daily_note_inputs daily_notes requests request_messages cards card_evidence approvals consultation_slots "
          "consultation_bookings consultation_notes feed_posts feed_comments feed_likes events notifications").split()
BASE = set("organizations classrooms users user_settings classroom_staff children child_guardians rooms "
           "staff_busy_blocks documents document_chunks document_classrooms menu_book org_events".split())


def source(connection):
    """기존 처리 함수를 임시 표에서 한 번 써요. FK 연결·이력과 고정 ID를 그대로 복사해요."""
    point = connection.begin_nested()
    try:
        for table in INSERT_ORDER:
            connection.execute(text(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP"))
            seq = connection.scalar(text("SELECT pg_get_serial_sequence(:table,'id') WHERE EXISTS (SELECT 1 FROM "
                "information_schema.columns WHERE table_schema='public' AND table_name=:name AND column_name='id')"),
                {"table": f"pg_temp.{table}", "name": table})
            if seq:
                connection.execute(text("SELECT setval(CAST(:seq AS regclass),11538000000,false)"), {"seq": seq})
            if table in BASE:
                where = "id=:org" if table == "organizations" else "org_id=:org"
                connection.execute(text(f"INSERT INTO pg_temp.{table} OVERRIDING SYSTEM VALUE "
                                        f"SELECT * FROM public.{table} WHERE {where}"), {"org": seed.ORG})
        connection.execute(text("SET LOCAL search_path=pg_temp,public"))
        dated = {key: json.loads((DATA / f"{key}.json").read_text()) for key in history.CLASSES}
        community = json.loads((DATA / "community.json").read_text())
        now = datetime.now(KST)
        history.seed_notes(connection, [date.fromisoformat(d) for d in dated['star']], dated=dated)
        history.seed_requests(connection, now.date(), [], False, requests=community['requests'])
        history.seed_consultations(connection, now.date(), now, consultations=community['consultations'])
        history.seed_feed(connection, now, False, posts=community['posts'])
        connection.execute(text("UPDATE notifications SET deliver_after=created_at,sent_at=created_at, "
                                "next_attempt_at=created_at,read_at=created_at,dedupe_key='semester:' || dedupe_key"))
        return {table: [dict(row) for row in connection.execute(text(f"SELECT * FROM pg_temp.{table}")).mappings()]
                for table in TABLES}
    finally:
        point.rollback()


def missing(connection, source, convert):
    """기존 날짜의 입력·알림장과 사람이 지운 행까지 보존하고 새 행의 자식만 고릅니다."""
    org = convert(seed.ORG)
    existing = {t: set(connection.scalars(text(f"SELECT id FROM public.{t} WHERE org_id=:org"), {"org": org}))
                for t in TABLES if t not in ('feed_likes', 'card_evidence')}
    days = set(connection.execute(text("SELECT classroom_id,note_date FROM daily_note_inputs WHERE org_id=:org"), {"org": org}))
    noted = set(connection.execute(text("SELECT child_id,note_date FROM daily_notes WHERE org_id=:org"), {"org": org}))
    children = set(connection.scalars(text("SELECT id FROM children WHERE org_id=:org AND withdrawn_at IS NULL"), {"org": org}))
    links = set(connection.execute(text("SELECT child_id,user_id FROM child_guardians WHERE org_id=:org"), {"org": org}))
    inputs = {r['id'] for r in source['daily_note_inputs'] if (convert(r['classroom_id']),r['note_date']) not in days}
    notes = {r['id'] for r in source['daily_notes'] if r['input_id'] in inputs and convert(r['child_id']) in children
             and (convert(r['child_id']),r['note_date']) not in noted}
    requests = {r['id'] for r in source['requests'] if convert(r['id']) not in existing['requests']
                and convert(r['child_id']) in children and (convert(r['child_id']),convert(r['requester_id'])) in links}
    cards = {r['id'] for r in source['cards'] if r['request_id'] in requests or r['subject_id'] in inputs}
    bookings = {r['id'] for r in source['consultation_bookings'] if r['request_id'] in requests}
    posts = {r['id'] for r in source['feed_posts'] if convert(r['id']) not in existing['feed_posts']}
    chosen = dict(daily_note_inputs=lambda r: r['id'] in inputs, daily_notes=lambda r: r['id'] in notes,
        requests=lambda r: r['id'] in requests, request_messages=lambda r: r['request_id'] in requests,
        cards=lambda r: r['id'] in cards, card_evidence=lambda r: r['card_id'] in cards, approvals=lambda r: r['card_id'] in cards,
        consultation_slots=lambda r: r['card_id'] in cards, consultation_bookings=lambda r: r['id'] in bookings,
        consultation_notes=lambda r: r['booking_id'] in bookings, feed_posts=lambda r: r['id'] in posts,
        feed_comments=lambda r: r['post_id'] in posts, feed_likes=lambda r: r['post_id'] in posts,
        events=lambda r: r['daily_note_id'] in notes or r['request_id'] in requests,
        notifications=lambda r: r['request_id'] in requests or r['subject_id'] in notes | bookings | posts)
    selected = {t: [dict(r) for r in rows if chosen[t](r)] for t, rows in source.items()}
    meals = {(r['id'], r['note_date']): history.menu_line(connection, convert(r['classroom_id']), r['note_date'], org)
             for r in selected['daily_note_inputs']}
    for row in selected['daily_notes']:
        meal = meals[row['input_id'], row['note_date']]
        content = dict(row['content'], items=[item for item in row['content']['items'] if item['key'] != 'meal'])
        if meal:
            content['items'].insert(-1, meal)
        row.update(content=content, ai_original=content)
    return selected


def seed_semester(connection):
    # 협업 중 새 행을 넣는 두 실행이 같은 시연 자료를 두 번 만들지 않게 해요.
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('kg-demo-01:semester',0))"))
    staged, counts = source(connection), {}
    for tag in (None, 'film'):
        convert = (lambda value: qa_id('film', value)) if tag else (lambda value: value)
        if not connection.scalar(text("SELECT EXISTS(SELECT 1 FROM organizations WHERE id=:id)"), {'id': convert(seed.ORG)}):
            continue
        rows = missing(connection, staged, convert)
        if tag:
            copy_rows(connection, {'tag': tag}, rows)
        else:
            for table in INSERT_ORDER:
                if rows.get(table):
                    connection.execute(text(f"INSERT INTO public.{table} OVERRIDING SYSTEM VALUE "
                        f"SELECT * FROM jsonb_populate_record(NULL::public.{table},CAST(:row AS jsonb))"),
                        [{'row': json.dumps(r, default=str)} for r in rows[table]])
        seed_care_notes(connection, convert)
        counts[tag or 'demo'] = {t: len(r) for t, r in rows.items()}
    return counts


def index_semester():
    """일반 문서 근거가 있는 승인 답만 앱의 평소 함수로 색인해요. 개인 기록은 그 대상이 아니에요."""
    from app.core import users
    from app.core.db import transaction
    from app.modules.memories.saved_answers import remember_answer

    with transaction() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('kg-demo-01:semester',0))"))
        rows = connection.execute(text("""SELECT r.id,c.id AS card,c.draft,c.check_result,a.card_version
            FROM requests r JOIN cards c ON (c.request_id,c.org_id)=(r.id,r.org_id)
            JOIN approvals a ON (a.card_id,a.org_id)=(c.id,c.org_id)
            WHERE r.org_id=ANY(:orgs) AND r.client_request_id LIKE '%history:semester-%'
              AND r.type='inquiry' AND r.status='completed' AND c.draft->>'no_evidence'='false'
              AND NOT EXISTS (SELECT 1 FROM saved_answers s WHERE s.org_id=r.org_id AND s.source_card_id=c.id)
            ORDER BY r.org_id,r.id"""), {'orgs': [seed.ORG, qa_id('film', seed.ORG)]}).mappings().all()
        before = connection.scalar(text("SELECT count(*) FROM saved_answers"))
        for row in rows:
            req = dict(connection.execute(text("SELECT * FROM requests WHERE id=:id"), {'id': row['id']}).mappings().one())
            remember_answer(users.get_user(req['assignee_id'], connection),
                dict(id=row['card'], draft=row['draft'], check_result=row['check_result'], version=row['card_version']),
                req, {'text': row['draft']['text']})
        return connection.scalar(text("SELECT count(*) FROM saved_answers")) - before


if __name__ == '__main__':
    from app.core.db import transaction

    started = perf_counter()
    with transaction() as connection:
        counts = seed_semester(connection)
    print(json.dumps({'inserted': counts, 'indexed_answers': index_semester(), 'seconds': round(perf_counter() - started, 3)}, ensure_ascii=False))
