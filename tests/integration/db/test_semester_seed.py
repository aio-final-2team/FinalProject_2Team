"""[TEST] 학기 자료를 두 번 넣고 원 경계·사람 기록·돌봄 메모·지난 알림을 함께 확인해요."""
import json
from datetime import date
from time import perf_counter

from sqlalchemy import text

from app.core.qa_orgs import QA_ORGS, qa_id
from app.mock import seed
from app.modules.documents import embedding
from db.seeds import history, semester
from db.seeds.documents import seed_documents
from db.seeds.qa_orgs import INSERT_ORDER, copy_rows


def snapshot(c):
    return {t: c.scalars(text(f"SELECT to_jsonb(t)::text FROM public.{t} t ORDER BY to_jsonb(t)::text")).all()
            for t in [*semester.TABLES, 'memories', 'saved_answers', 'saved_answer_sources']}


def test_semester_rerun_preserves_people_and_qa(seeded_db, monkeypatch):
    monkeypatch.setattr(embedding, 'embed', lambda rows: (_ for _ in ()).throw(AssertionError('[TEST] unexpected embedding')))
    fixtures = json.loads((semester.DATA / 'community.json').read_text())
    dated = [json.loads((semester.DATA / f'{key}.json').read_text()) for key in ['star', 'sun']]
    assert all(any(r['child'] in d.get(r['date'], {}).get('lines', {}) for d in dated)
               for r in fixtures['requests'] + fixtures['consultations'])
    with seeded_db.begin() as c:
        seed_documents(c)
        # 본선 접속 없이 저장소의 QA 복사 함수로 두 원과 QA 원의 기본 명단만 준비해요.
        base = {t: [dict(r) for r in c.execute(text(f"SELECT * FROM {t} WHERE " +
                ('id=:org' if t == 'organizations' else 'org_id=:org')), {'org': seed.ORG}).mappings()]
                for t in INSERT_ORDER if t in semester.BASE}
        base["organizations"][0]["directory_id"] = None  # 원 명부는 QA 복제 대상 밖의 공용 표예요.
        for org in QA_ORGS:
            copy_rows(c, org, base, '[TEST] password hash')
        c.execute(text("INSERT INTO organizations(id,name) VALUES (:id,'[TEST] yc')"), {'id': qa_id('yc', seed.ORG)})
        c.execute(text("DELETE FROM menu_book WHERE org_id=:org"), {'org':qa_id('film',seed.ORG)})
        history.seed_notes(c, [date(2026, 9, 2)])
        c.execute(text("UPDATE daily_notes SET content='[\"TEST existing note\"]' WHERE org_id=:org"), {'org': seed.ORG})
        old = snapshot(c)
        # 옛 시드의 동일 문구를 넣은 뒤 일부만 고치거나 지워요.
        legacy = json.loads((seed.fixtures_dir() / 'memories/care_notes.json').read_text())
        for index, row in enumerate(r for r in legacy if r.get('legacy_content')):
            data = {'is_virtual': True}
            if row['legacy_content'] == '견과류 알레르기가 있어요.':
                data.update(category='알레르기', items=['견과류'])
            else:
                data['category_checked'] = True
            c.execute(text("""INSERT INTO memories(org_id,owner_id,child_id,kind,content,structured,confirm_status)
                VALUES (:org,:owner,:child,'care_note',:content,CAST(:data AS jsonb),:status)"""),
                dict(org=seed.ORG, owner=row['owner_id'], child=row['child_id'], content=row['legacy_content'],
                     data=json.dumps(data), status=row['confirm_status']))
        c.execute(text("UPDATE memories SET content='[TEST] 직접 고친 글' WHERE child_id=:child AND content LIKE '낮잠%'"),
                  {'child': history.CHILDREN['나래']['id']})
        c.execute(text("UPDATE memories SET content='',structured='{}',deleted_at=now() WHERE child_id=:child AND content LIKE '낮잠%'"),
                  {'child': history.CHILDREN['마루']['id']})
        kept = c.scalars(text("SELECT to_jsonb(m)::text FROM memories m WHERE content='[TEST] 직접 고친 글' OR deleted_at IS NOT NULL ORDER BY id")).all()
        # 보통 2주 시드도 첫 실행에서 읽음 처리 범위에 섞이지 않아야 해요.
        qa_before = {t: c.scalars(text(f"SELECT to_jsonb(t)::text FROM {t} t WHERE org_id NOT IN (:demo,:film) ORDER BY to_jsonb(t)::text"), {'demo':seed.ORG,'film':qa_id('film',seed.ORG)}).all() for t in [*semester.TABLES,'memories']}
        before_notices = c.scalars(text("SELECT to_jsonb(n)::text FROM notifications n ORDER BY id")).all()
        started = perf_counter()
        counts = semester.seed_semester(c)
        first = perf_counter() - started
        after = snapshot(c)
        started = perf_counter()
        repeated = semester.seed_semester(c)
        second = perf_counter() - started
        assert snapshot(c) == after
        assert {t: c.scalars(text(f"SELECT to_jsonb(t)::text FROM {t} t WHERE org_id NOT IN (:demo,:film) ORDER BY to_jsonb(t)::text"), {'demo':seed.ORG,'film':qa_id('film',seed.ORG)}).all() for t in [*semester.TABLES,'memories']} == qa_before
        assert all(not sum(t.values()) for t in repeated.values())
        for table in ['daily_note_inputs', 'daily_notes', 'events', 'notifications']:
            assert set(old[table]) <= set(after[table])
        assert c.scalars(text("SELECT to_jsonb(m)::text FROM memories m WHERE content='[TEST] 직접 고친 글' OR deleted_at IS NOT NULL ORDER BY id")).all() == kept
        assert set(before_notices) <= set(after['notifications'])
        assert counts['demo']['daily_notes'] == 2748 and counts['film']['daily_notes'] == 2788
        assert counts['demo']['requests'] == counts['film']['requests'] == 82  # 보호자 연결 없는 해든 문의 한 건 제외
        for label, org in [('demo', seed.ORG), ('film', qa_id('film', seed.ORG))]:
            args = {'org': org}
            assert c.scalar(text("SELECT count(*) FROM requests WHERE org_id=:org AND client_request_id LIKE '%semester-%' AND status<>'completed'"), args) == 0
            assert counts[label]['card_evidence'] == 5
            assert counts[label]['consultation_notes'] == 13 and counts[label]['feed_posts'] == 12
            assert c.scalar(text("SELECT count(*) FROM notifications WHERE org_id=:org AND dedupe_key LIKE '%semester:%' AND (status<>'sent' OR read_at IS NULL OR sent_at>='2026-12-12')"), args) == 0
            assert c.scalar(text("SELECT count(*) FROM notifications WHERE org_id=:org AND status IN ('pending','sending','retry') AND dedupe_key LIKE '%semester:%'"), args) == 0
            assert c.scalar(text("SELECT count(*) FROM memories WHERE org_id=:org AND kind='care_note' AND structured->>'category'='알레르기' AND deleted_at IS NULL"), args) == 4
            assert c.scalar(text("SELECT count(*) FROM daily_notes WHERE org_id=:org AND note_date<'2026-11-01' AND content->'items' @> '[{\"key\":\"meal\"}]'"), args) == 0
        assert c.scalar(text("SELECT count(*) FROM daily_notes WHERE org_id=:org AND content->'items' @> '[{\"key\":\"meal\"}]'"), {'org':qa_id('film',seed.ORG)}) == 0
        assert c.scalar(text("SELECT count(*) FROM daily_notes WHERE org_id=:org AND note_date>='2026-11-01' AND content->'items' @> '[{\"key\":\"meal\"}]'"), {'org':seed.ORG}) > 0
        assert c.scalar(text("SELECT count(*) FROM requests WHERE client_request_id LIKE '%semester-%' AND org_id NOT IN (:demo,:film)"),
                        {'demo':seed.ORG, 'film':qa_id('film',seed.ORG)}) == 0
        assert c.scalar(text("SELECT count(*) FROM daily_notes WHERE note_date BETWEEN '2026-09-01' AND '2026-12-11' AND org_id NOT IN (:demo,:film)"),
                        {'demo':seed.ORG, 'film':qa_id('film',seed.ORG)}) == 0
        # 실제 아이 메모가 원문 그대로 들어가고 안 온 날에는 생기지 않았어요.
        for key in ['star', 'sun']:
            dated = json.loads((semester.DATA / f'{key}.json').read_text())
            for r in c.execute(text("SELECT n.child_id,n.note_date,n.content FROM daily_notes n JOIN daily_note_inputs i ON i.id=n.input_id "
                                    "WHERE n.org_id=:org AND i.classroom_id=:room AND n.note_date<='2026-12-11' AND n.note_date<>'2026-09-02'"),
                               {'org':seed.ORG,'room':history.CLASSES[key][0]}).mappings():
                child = next(ch for ch in seed.CHILDREN if ch['id'] == r['child_id'])
                expected = dated[str(r['note_date'])]['lines'][child['display_name']]
                assert next(item['value'] for item in r['content']['items'] if item['key']=='child') == expected
        print('[TEST] semester_counts=' + json.dumps(counts, sort_keys=True))
        print(f'[TEST] semester_seconds first={first:.3f} second={second:.3f}')
        print('[TEST] no external embedding; QA unchanged; existing notes/notifications/manual/deleted memories preserved')
    # 문서 근거가 있는 다섯 답만 기존 기억 함수가 색인하고, 같은 카드를 다시 색인하지 않아요.
    calls = []
    monkeypatch.setattr(embedding, 'enabled', lambda: True)
    def vectors(rows):
        calls.extend(rows)
        return [[1.] + [0.] * 1023 for _ in rows]
    monkeypatch.setattr(embedding, 'embed', vectors)
    assert semester.index_semester() == 10
    assert semester.index_semester() == 0 and len(calls) == 10
    print('[TEST] saved_answers=10 via normal remember_answer; rerun=0; model stub inputs=10; real calls=0')
    from app.core.users import get_user
    from app.modules.daily_notes.notes import list_notes
    page = list_notes(get_user(seed.PARENT), date(2026, 11, 3), None, 1, 20, '-created_at')
    assert page['total'] == 1 and page['items'][0]['child_id'] == seed.CHILD
    print('[TEST] parent date API service reads November note with guardian scope')
