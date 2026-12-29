"""[TEST] 담임이 원장에게 남긴 말은 교직원 카드에서만 보여요."""
import os
import re
from pathlib import Path
from uuid import UUID

import pytest

from app.mock import seed, store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

NOTE = "[TEST] 답변 전에 비용 예외를 허용할지 확인해 주세요."
NEXT = "[TEST] 환불 기준도 함께 확인해 주세요."
ASSETS = Path(__file__).resolve().parents[3] / 'Docs/QA/assets/화면/2026-12-29_원장_보고'


def escalate(client, teacher, cid, note=None):
    version = detail(client, teacher, cid)['card']['version']
    body = dict(version=version, decision='escalate')
    if note is not None:
        body['reason_text'] = note
    result = client.post(f'{BASE}/cards/{cid}/decisions', headers=teacher, json=body)
    assert result.status_code == 200, result.text
    return result.json()['next_card_id']


def test_last_note_keeps_author_time_and_previous_approval(client, parent, teacher, director):
    rid, cid = create(client, parent, teacher, type='inquiry')
    report = escalate(client, teacher, cid, NOTE)
    shown = detail(client, director, report)['escalation_note']
    assert shown['text'] == NOTE and shown['by']['id'] == str(seed.TEACHER) and shown['at']
    instructed = client.post(f'{BASE}/cards/{report}/instructions', headers=director,
                            json=dict(version=detail(client, director, report)['card']['version'], instruction='[TEST] 다시 확인해 주세요.'))
    assert instructed.status_code == 200, instructed.text
    report = escalate(client, teacher, cid, NEXT)
    assert detail(client, director, report)['escalation_note']['text'] == NEXT
    assert [a.reason_text for a in store.state().approvals if a.decision == 'escalate'] == [NOTE, NEXT]
    assert NOTE not in client.get(f'{BASE}/requests/{rid}', headers=parent).text
    assert NEXT not in client.get(f'{BASE}/requests/{rid}', headers=parent).text
    assert client.get(f'{BASE}/cards/{report}', headers=parent).status_code == 403


def test_empty_note_keeps_the_existing_card_and_overlong_note_is_rejected(client, parent, teacher, director):
    rid, cid = create(client, parent, teacher, type='inquiry')
    invalid = client.post(f'{BASE}/cards/{cid}/decisions', headers=teacher,
                          json=dict(version=1, decision='escalate', reason_text='가' * 501))
    assert invalid.status_code == 422
    report = escalate(client, teacher, cid)
    shown = detail(client, director, report)
    assert shown['escalation_note'] is None
    assert shown['card']['summary']
    assert 'escalation_note' not in client.get(f'{BASE}/requests/{rid}', headers=parent).json()


@pytest.mark.parametrize('surface', ['thread', 'card'])
@pytest.mark.parametrize('width', [390, 1280])
def test_write_save_then_read_as_director_on_both_screens(day, client, parent, teacher, director, surface, width):
    from playwright.sync_api import expect
    page, open_page, writes = day
    page.set_viewport_size(dict(width=width, height=900))
    rid, cid = create(client, parent, teacher, type='inquiry')
    old = surface == 'card'
    path = f'/teacher/old/inbox/{cid}' if old else f'/teacher/inbox/{cid}'
    open_page('teacher', path)
    page.get_by_role('button', name='원장님께 보고', exact=True).wait_for() if old else page.get_by_role('button', name='더 보기', exact=True).wait_for()
    phase = os.getenv('ESC_SCREENSHOT_PHASE', 'after')
    ASSETS.mkdir(parents=True, exist_ok=True)
    if phase == 'before':
        page.screenshot(path=str(ASSETS / f'before_{surface}_{width}_teacher.png'), full_page=True)
        report = escalate(client, teacher, cid, NOTE)
    else:
        if not old:
            page.get_by_role('button', name='더 보기', exact=True).click()
        page.get_by_role('button' if old else 'menuitem', name='원장님께 보고', exact=True).click()
        sheet = page.get_by_role('dialog')
        box = sheet.get_by_role('textbox', name='원장님께 물을 말', exact=True)
        box.fill('가' * 501)
        assert len(box.input_value()) == 500
        box.fill(NOTE)
        if old:
            expect(sheet).to_have_css('opacity', '1')
        page.screenshot(path=str(ASSETS / f'after_{surface}_{width}_teacher.png'), full_page=True)
        sheet.get_by_role('button', name='보고하기', exact=True).click(delay=500)
        expect(sheet).to_have_count(0)
        posted = [body for method, path, body in writes if method == 'POST' and path == f'{BASE}/cards/{cid}/decisions']
        assert len(posted) == 1 and posted[0]['reason_text'] == NOTE
        report = next(str(c.id) for c in store.cards_of(UUID(rid)) if c.kind == 'director_report')
    open_page('director', f'/director/inbox/{report}')
    page.get_by_text(NOTE, exact=True).wait_for() if phase != 'before' else page.get_by_role('article').get_by_role('heading', name='[TEST] 버스가 늦었어요', exact=True).wait_for()
    page.screenshot(path=str(ASSETS / f'{phase}_{surface}_{width}_director.png'), full_page=True)
    shown = page.get_by_role('region', name='원장님께 물을 말', exact=True)
    expect(shown.get_by_text(NOTE, exact=True)).to_be_visible()
    expect(shown.get_by_text(store.state().users[seed.TEACHER].display_name, exact=False)).to_be_visible()
    expect(shown).to_contain_text(re.compile(r"\d{1,2}:\d{2}"))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
