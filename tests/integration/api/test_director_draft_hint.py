"""[TEST] 원장 지시를 못 본 AI 초안을 그대로 보낼 때만 확인 안내를 보여요."""
import os
from pathlib import Path
from uuid import UUID

import pytest

from app.mock import store
from tests.integration.api.helpers import BASE
from tests.integration.api.test_cards import create, detail
from tests.integration.api.test_day_note_screens import day as day
from tests.integration.api.test_mt_web_reviews import browser as browser, web as web

HINT = 'AI는 원장님 지시를 보지 못해요. 답에 들어갔는지 확인해 주세요.'
DRAFT = '[TEST] 확인한 기준에 따라 안내해 드릴게요.'
INSTRUCTION = '[TEST] 이번에는 예외를 적용할지 담임이 확인해 주세요.'
ASSETS = Path(__file__).resolve().parents[3] / 'Docs/QA/assets/화면/2026-12-29_원장_지시_확인'


def prepare(client, parent, teacher, director, *, instruction=True, draft=DRAFT):
    rid, cid = create(client, parent, teacher, type='inquiry', body='[TEST] 준비물을 알려 주세요.')
    card = store.state().cards[UUID(cid)]
    card.draft.update(text=draft, no_evidence=False)
    card.check_result = dict(passed=True, issues=[], attempt=1)
    card.check_attempts = 1
    if instruction:
        report = client.post(f'{BASE}/cards/{cid}/decisions', headers=teacher,
                             json=dict(version=card.version, decision='escalate'))
        assert report.status_code == 200, report.text
        key = report.json()['next_card_id']
        instructed = client.post(f'{BASE}/cards/{key}/instructions', headers=director,
                                 json=dict(version=detail(client, director, key)['card']['version'], instruction=INSTRUCTION))
        assert instructed.status_code == 200, instructed.text
    return rid, cid


@pytest.mark.parametrize('width', [390, 1280])
@pytest.mark.parametrize('surface', ['thread', 'list', 'card'])
def test_hint_tracks_exact_editing_and_never_blocks_sending(day, client, parent, teacher, director, width, surface):
    from playwright.sync_api import expect
    page, open_page, writes = day
    page.set_viewport_size(dict(width=width, height=900))
    def open_card(cid):
        path = '/teacher/inbox' if surface == 'list' else f'/teacher/old/inbox/{cid}' if surface == 'card' else f'/teacher/inbox/{cid}'
        open_page('teacher', path)
        if surface == 'list':
            page.locator(f'a[href="/teacher/inbox/{cid}"]').first.click()
            page.wait_for_url(f'**/teacher/inbox/{cid}')
        field = page.locator('textarea').first if surface == 'card' else page.get_by_role('textbox', name='답장 내용', exact=True)
        expect(field).to_be_visible()
        return field
    rid, cid = prepare(client, parent, teacher, director)
    field = open_card(cid)
    expect(field).to_have_value(DRAFT)
    phase = os.getenv('DIRECT_SCREENSHOT_PHASE', 'after')
    ASSETS.mkdir(parents=True, exist_ok=True)
    if phase == 'before':
        page.screenshot(path=str(ASSETS / f'before_{surface}_{width}.png'), full_page=True)
    hint = page.get_by_text(HINT, exact=True)
    expect(hint).to_be_visible()
    field.fill(DRAFT + ' ')
    expect(hint).to_have_count(0)  # 공백도 한 글자 수정이에요.
    field.fill(DRAFT + ' 확인했어요.')
    expect(hint).to_have_count(0)
    field.fill(DRAFT)
    expect(hint).to_be_visible()
    hint.scroll_into_view_if_needed()
    page.screenshot(path=str(ASSETS / f'after_{surface}_{width}.png'), full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    with page.expect_response(f'**/api/v1/cards/{cid}/decisions', timeout=15000) as saved:
        if surface == 'card':
            page.get_by_role('button', name='승인하고 보내기', exact=True).click()
            page.get_by_role('dialog').get_by_role('button', name='보내기', exact=True).click(delay=500)
        else:
            page.get_by_role('button', name='보내기', exact=True).click()
    assert saved.value.status == 200
    sent = client.get(f'{BASE}/requests/{rid}', headers=parent).json()['messages']
    assert sent[-1]['body'] == DRAFT and HINT not in str(sent)
    posted = [body for method, path, body in writes if method == 'POST' and path == f'{BASE}/cards/{cid}/decisions']
    assert posted and all(HINT not in str(body) for body in posted)
    # 원문으로 되돌렸어도 옛 편집 화면은 본문을 함께 보내므로 그 갈래는 보존해요.
    expected = dict(version=2, decision='edit_approve', edited_content=dict(text=DRAFT)) if surface == 'card' else dict(version=2, decision='approve')
    assert posted == [expected]
    _, no_instruction = prepare(client, parent, teacher, director, instruction=False)
    open_card(no_instruction)
    expect(page.get_by_text(HINT, exact=True)).to_have_count(0)
    _, handwritten = prepare(client, parent, teacher, director, draft='')
    field = open_card(handwritten)
    field.fill('[TEST] 담임이 직접 확인해서 쓴 답이에요.')
    expect(page.get_by_text(HINT, exact=True)).to_have_count(0)
