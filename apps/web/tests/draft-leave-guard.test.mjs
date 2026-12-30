import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test, { afterEach, beforeEach } from 'node:test';
import { fixture } from './render.mjs';

const guard = await fixture(`export * from '@/lib/draftGuard';`);
const routerSrc = await readFile(new URL('../src/app/router.tsx', import.meta.url), 'utf8');
const threadSrc = await readFile(new URL('../src/v2/live/ThreadV2.tsx', import.meta.url), 'utf8');
const sessionSrc = await readFile(new URL('../src/app/session.tsx', import.meta.url), 'utf8');
const cardDetailSrc = await readFile(new URL('../src/features/inbox/CardDetail.tsx', import.meta.url), 'utf8');

const loc = (pathname, search = '', hash = '') => ({ pathname, search, hash });
const makeField = (value, opts = {}) => ({
  value,
  isConnected: opts.isConnected ?? true,
  matches: () => opts.matches ?? true,
  closest: (sel) => {
    if (sel === '[role="search"]' && opts.search) return {};
    if (sel.includes('[role="dialog"]') && opts.modal) return {};
    return null;
  },
});

beforeEach(() => {
  guard.clearTrackedDrafts();
});

afterEach(() => {
  guard.clearTrackedDrafts();
});

test('[TEST] 쓰던 글이 있으면 POP·PUSH·REPLACE 이동을 모두 막아요', () => {
  const field = makeField('원래 초안');
  guard.trackDraftField(field);
  field.value = '고친 답장';
  for (const historyAction of ['POP', 'PUSH', 'REPLACE']) {
    assert.equal(
      guard.shouldBlockDraftLeave({
        currentLocation: loc('/teacher/inbox/c1'),
        nextLocation: loc('/teacher/home'),
        historyAction,
      }),
      true,
    );
  }
});

test('[TEST] 같은 주소 이동은 막지 않고 우회 토큰도 소모하지 않아요', () => {
  const field = makeField('');
  guard.trackDraftField(field);
  field.value = '쓰는 중';
  guard.allowDraftLeave(500);
  assert.equal(
    guard.shouldBlockDraftLeave({
      currentLocation: loc('/teacher/inbox/c1', '?a=1', '#x'),
      nextLocation: loc('/teacher/inbox/c1', '?a=1', '#x'),
      historyAction: 'POP',
    }),
    false,
  );
  // 같은 주소 이동에서는 우회 토큰이 그대로 남아 다음 실제 이동을 통과시켜야 한다.
  assert.equal(
    guard.shouldBlockDraftLeave({
      currentLocation: loc('/teacher/inbox/c1', '?a=1', '#x'),
      nextLocation: loc('/teacher/inbox'),
      historyAction: 'PUSH',
    }),
    false,
  );
  // 단발 토큰이 소모된 뒤 다음 이동은 다시 막아야 한다.
  assert.equal(
    guard.shouldBlockDraftLeave({
      currentLocation: loc('/teacher/inbox/c1', '?a=1', '#x'),
      nextLocation: loc('/teacher/home'),
      historyAction: 'PUSH',
    }),
    true,
  );
});

test('[TEST] 로그인·가입·동의 화면으로 가거나 거기서 떠날 때는 막지 않아요', () => {
  const field = makeField('');
  guard.trackDraftField(field);
  field.value = '쓰던 글';
  for (const next of ['/login', '/signup', '/signup/start', '/auth/kakao/callback', '/consents/agree', '/']) {
    assert.equal(
      guard.shouldBlockDraftLeave({
        currentLocation: loc('/teacher/inbox/c1'),
        nextLocation: loc(next),
        historyAction: 'PUSH',
      }),
      false,
      next,
    );
  }
  assert.equal(
    guard.shouldBlockDraftLeave({
      currentLocation: loc('/login'),
      nextLocation: loc('/teacher/home'),
      historyAction: 'PUSH',
    }),
    false,
  );
});

test('[TEST] 빈 칸·공백·원래 값·분리된 칸·검색창·시트 안·data-nodraft 칸은 막지 않아요', () => {
  const blank = makeField('원문');
  guard.trackDraftField(blank);
  blank.value = '   ';
  assert.equal(guard.hasDirtyDraft(), false);

  blank.value = '원문';
  assert.equal(guard.hasDirtyDraft(), false);

  blank.value = '수정됨';
  blank.isConnected = false;
  assert.equal(guard.hasDirtyDraft(), false);

  const searchField = makeField('', { search: true });
  guard.trackDraftField(searchField);
  searchField.value = '검색어';
  assert.equal(guard.hasDirtyDraft(), false);

  const modalField = makeField('', { modal: true });
  guard.trackDraftField(modalField);
  modalField.value = '시트 안 메모';
  assert.equal(guard.hasDirtyDraft(), false);

  const nodraftField = makeField('', { matches: false });
  guard.trackDraftField(nodraftField);
  nodraftField.value = '자동 저장';
  assert.equal(guard.hasDirtyDraft(), false);
});

test('[TEST] router·ThreadV2·session·CardDetail이 공통 가드와 연결돼 있어요', () => {
  assert.match(routerSrc, /DraftLeaveGuard/);
  assert.match(threadSrc, /allowDraftLeave\(\)/);
  assert.match(sessionSrc, /clearTrackedDrafts\(\)/);
  /* 받은함 답장은 저절로 저장돼 돌아와도 남아 있으니 두 칸 모두 묻지 않아요 */
  assert.equal(cardDetailSrc.match(/<textarea ref=\{answer\} data-nodraft=""/g)?.length, 2);
});
