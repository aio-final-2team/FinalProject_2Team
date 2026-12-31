import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const careV2Mod = await fixture(`
import { CareSheet, useCareAct } from '@/v2/live/CareV2';
import { renderToStaticMarkup } from 'react-dom/server';
export { useCareAct };
export const renderSheet = (c) => renderToStaticMarkup(<CareSheet c={c} busy={false} onClose={() => {}} onAct={() => {}} />);
`, {
  'react': `export * from 'react'; export const useState = (init) => [typeof init === 'function' ? init() : init, () => {}]; export const useRef = (v) => ({ current: v });`,
  '@/api/care': `export const useCareDecision = () => ({ isPending: false, mutate: (args, callbacks) => globalThis.whoCareCalls.push({ args, callbacks }) });
    export const CHECK_LABEL = { date: '날짜 확인 안내' };
    export const MISSING_LABEL = {};
    export const SAID_LABEL = '보호자가 마지막에 보낸 글';
    export const careDay = (c) => c.care_date ?? '2026-12-30';
    export const careSaid = () => null;
    export const careSaidShort = (s) => s;
    export const careWas = () => '';
    export const useCareRequests = () => ({ data: [] });`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/v2/live/OnState': `export const Fail = ({ children }) => <div>{children}</div>; export const LoadFail = () => null;`,
  '@/v2/live/ListRow': `export const ListRow = () => null;`,
  '@/v2/live/InboxV2': `export const Empty = () => null;`,
  '@/v2/live/media': `export const Face = () => null; export const useClassId = () => null; export const useKidPhotos = () => () => null;`,
  '@/v2/live/useSheetDrag': `export const useSheetDrag = () => ({ close: () => {}, grab: null, leave: () => {} });`,
  '@/components/useSheetBack': `export const useSheetBack = () => {};`,
  '@/api/requests': `export const useRequest = () => ({ data: { messages: [{ id: 1, sender_type: 'user', sender_role: 'parent', body: '오늘은 옆집 이모가 데리러 가요', created_at: '2026-12-30T10:00:00+09:00' }] } });`,
});

const sectionSource = readFileSync('src/features/care/CareSection.tsx', 'utf8') + '\nexport { ConfirmSheet };\n';
const careSectionMod = await fixture(sectionSource, {
  '@/api/care': `export const MISSING_LABEL = {}; export const SAID_LABEL = '보호자가 마지막에 보낸 글';
    export const careDay = (c) => c.care_date ?? '2026-12-30';
    export const careByDay = (items) => ({ now: items.filter((x) => x.status === 'received' || x.status === 'assigned'), past: [], next: [], unknown: [] });
    export const careSaid = () => null; export const careSaidShort = (s) => s; export const careWas = () => '';
    export const useCareRequests = () => ({ data: globalThis.whoDirectorItems ?? [], isLoading: false, isError: false });
    export const useCareDecision = () => ({ isPending: false, mutate: () => {} });`,
  '@/api/requests': `export const useRequest = () => ({ data: { care: { pickup_name: '김이모', pickup_relation: '이모' }, messages: [{ sender_type: 'user', sender_role: 'parent', body: '오늘은 옆집 이모가 데리러 가요' }] } });`,
  '@/components/Button': `export const Button = ({ children, lockedReason, disabled }) => <div>{lockedReason ? <span>{lockedReason}</span> : null}<button disabled={disabled || !!lockedReason}>{children}</button></div>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => <div>{children}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/Sheet': `export const Sheet = ({ open, children }) => open ? <div>{children}</div> : null;`,
  '@/v2/live/CareV2': `export const careWasLine = () => '';`,
  '@/domain/notes': `export const dateLabel = (d) => d; export const todayKST = () => '2026-12-30';`,
});

const baseUnreg = {
  id: 'u1',
  type: 'pickup',
  title: '오늘은 옆집 이모가 데리러 가요',
  status: 'received',
  status_label: '접수됨',
  next_action: 'confirm',
  version: 1,
  unregistered_pickup: true,
  pickup_name: '김이모',
  pickup_relation: '옆집 이모',
  pickup_time: '16:00',
  missing_fields: [],
  care_date: '2026-12-30',
  created_at: '2026-12-30T10:00:00+09:00',
  updated_at: '2026-12-30T10:00:00+09:00',
  child_name: '하늘',
  pickup_checks: [],
};

test('[TEST] 담임 시트는 등록 안 된 분 확인·인계 시 직접 확인 선택 전 단추를 잠가요', () => {
  const confirmHtml = careV2Mod.renderSheet(baseUnreg);
  assert.match(confirmHtml, /class="uband"/);
  assert.match(confirmHtml, /role="radiogroup"/);
  assert.match(confirmHtml, /보호자에게 전화로 확인했어요/);
  assert.match(confirmHtml, /보호자와 직접 확인했어요/);
  assert.match(confirmHtml, /오신 분의 신분을 확인했어요/);
  assert.match(confirmHtml, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);
  assert.doesNotMatch(confirmHtml, /<button[^>]+disabled=""[^>]*>거절<\/button>/);

  const completeHtml = careV2Mod.renderSheet({
    ...baseUnreg,
    status: 'assigned',
    next_action: 'complete',
    pickup_checks: [{ step: 'confirm', method: 'guardian_call', at: '2026-12-30T11:05:00+09:00', by: '별빛반 선생님' }],
  });
  assert.match(completeHtml, /별빛반 선생님/);
  assert.match(completeHtml, /보호자 전화 확인/);
  assert.match(completeHtml, /보호자 확인과 신분 확인을 모두 했어요/);
  assert.match(completeHtml, /<button[^>]+disabled=""[^>]*>인계했어요<\/button>/);
});

test('[TEST] 담임 시트는 등록된 분 하원은 선택 없이 바로 한 번에 누를 수 있어요', () => {
  const regConfirm = careV2Mod.renderSheet({ ...baseUnreg, unregistered_pickup: false, pickup_name: '하늘이 보호자', pickup_relation: 'mother' });
  assert.doesNotMatch(regConfirm, /role="radiogroup"/);
  assert.doesNotMatch(regConfirm, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);

  const regComplete = careV2Mod.renderSheet({ ...baseUnreg, unregistered_pickup: false, status: 'assigned', next_action: 'complete' });
  assert.doesNotMatch(regComplete, /role="radiogroup"/);
  assert.doesNotMatch(regComplete, /<button[^>]+disabled=""[^>]*>인계했어요<\/button>/);
});

test('[TEST] useCareAct는 선택한 pickup_check를 서버 결정 요청으로 그대로 넘겨요', () => {
  globalThis.whoCareCalls = [];
  const { act } = careV2Mod.useCareAct();
  act(baseUnreg, 'confirm', undefined, { done: () => {}, stale: () => {}, pickup_check: 'guardian_call' });
  assert.equal(globalThis.whoCareCalls.length, 1);
  assert.equal(globalThis.whoCareCalls[0].args.pickup_check, 'guardian_call');
});

test('[TEST] 원장 화면 목록은 누가 무엇을 확인했는지와 미기록을 구분해 보여요', () => {
  globalThis.whoDirectorItems = [
    {
      ...baseUnreg,
      id: 'd1',
      status: 'assigned',
      next_action: 'complete',
      pickup_checks: [{ step: 'confirm', method: 'guardian_call', at: '2026-12-30T11:05:00+09:00', by: '별빛반 선생님' }],
    },
    {
      ...baseUnreg,
      id: 'd2',
      status: 'assigned',
      next_action: 'complete',
      pickup_checks: [{ step: 'confirm', method: null, at: '2026-12-30T11:10:00+09:00', by: '햇님반 선생님' }],
    },
    {
      ...baseUnreg,
      id: 'd3',
      unregistered_pickup: false,
      status: 'assigned',
      next_action: 'complete',
      pickup_checks: [],
    },
  ];
  const html = renderToStaticMarkup(createElement(careSectionMod.CareSection, { all: true }));
  assert.match(html, /직접 확인 기록/);
  assert.match(html, /별빛반 선생님/);
  assert.match(html, /보호자 전화 확인/);
  assert.match(html, /11:05/);
  assert.match(html, /햇님반 선생님/);
  assert.match(html, /확인 방법 미기록/);
  // 미등록 하원 완료 카드에는 선택 칩이 있고 선택 전 인계했어요가 잠겨요.
  assert.match(html, /role="radiogroup"/);
  assert.match(html, /<button[^>]+disabled=""[^>]*>인계했어요<\/button>/);
});

test('[TEST] 원장 확인 시트는 등록 안 된 분이면 직접 확인 방법을 고르기 전 잠겨요', () => {
  const html = renderToStaticMarkup(createElement(careSectionMod.ConfirmSheet, {
    c: baseUnreg, busy: false, onClose: () => {}, onConfirm: () => {}, onReject: () => {},
  }));
  assert.match(html, /role="radiogroup"/);
  assert.match(html, /보호자에게 전화로 확인했어요/);
  assert.match(html, /직접 확인한 내용을 골라 주세요/);
  assert.match(html, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);
  assert.doesNotMatch(html, /오늘 알림장에 “미등록 인계자 확인”이 함께 남아요/);

  const regHtml = renderToStaticMarkup(createElement(careSectionMod.ConfirmSheet, {
    c: { ...baseUnreg, unregistered_pickup: false }, busy: false, onClose: () => {}, onConfirm: () => {}, onReject: () => {},
  }));
  assert.doesNotMatch(regHtml, /role="radiogroup"/);
  assert.doesNotMatch(regHtml, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);
});

const helperMod = await fixture(`export { PICKUP_CHECK_OPTIONS, pickupCheckLine, pickupCheckSummary } from '@/features/care/pickupCheck';`);

test('[TEST] 다른 경고(.ai)와 미등록 경고(.uband)·선택(.rchoices)이 함께 떠도 겹치지 않고 모두 보여요', () => {
  const html = careV2Mod.renderSheet({ ...baseUnreg, care_checks: ['date'] });
  assert.match(html, /class="ai"/);
  assert.match(html, /날짜 확인 안내/);
  assert.match(html, /class="uband"/);
  assert.match(html, /role="radiogroup"/);
});

test('[TEST] 마친 미등록 하원 시트에는 확인과 인계 기록이 모두 남고 날짜가 다르면 날짜도 함께 보여요', () => {
  const completedHtml = careV2Mod.renderSheet({
    ...baseUnreg,
    status: 'completed',
    next_action: null,
    completed_at: '2026-12-30T16:02:00+09:00',
    pickup_checks: [
      { step: 'confirm', method: 'guardian_call', at: '2026-12-30T11:05:00+09:00', by: '별빛반 선생님' },
      { step: 'complete', method: 'both', at: '2026-12-30T16:02:00+09:00', by: '원장님' },
    ],
  });
  assert.match(completedHtml, /직접 확인 기록/);
  assert.match(completedHtml, /확인 · 별빛반 선생님 · 보호자 전화 확인/);
  assert.match(completedHtml, /인계 · 원장님 · 보호자·신분 모두 확인/);
  assert.doesNotMatch(completedHtml, /role="radiogroup"/);

  assert.equal(
    helperMod.pickupCheckLine({ step: 'confirm', method: 'guardian_call', at: '2026-12-28T11:05:00+09:00', by: '별빛반 선생님' }, '2026-12-30'),
    '확인 · 별빛반 선생님 · 보호자 전화 확인 · 12월 28일 11:05',
  );
  assert.equal(
    helperMod.pickupCheckSummary(baseUnreg, '등록 안 된 분'),
    '등록 안 된 분 · 직접 확인 필요',
  );
  assert.equal(
    helperMod.pickupCheckSummary({ ...baseUnreg, next_action: 'complete', pickup_checks: [{ step: 'confirm', method: 'guardian_call', at: '2026-12-30T11:05:00+09:00', by: '별빛반 선생님' }] }, '등록 안 된 분'),
    '등록 안 된 분 · 보호자 전화 확인',
  );
  assert.equal(helperMod.pickupCheckSummary({ ...baseUnreg, unregistered_pickup: false }, '등록 안 된 분'), null);
});


test('[TEST] 확인한 인계자의 등록이 바뀌면 원래 사람을 보존하고 직접 확인을 다시 골라요',()=>{
 const html=careV2Mod.renderSheet({...baseUnreg,unregistered_pickup:false,pickup_recheck:true,pickup_name:'하늘이 보호자',status:'assigned',next_action:'complete'});
 assert.match(html,/이 분의 등록이 바뀌었어요/);
 assert.match(html,/보내기 전에 무엇을 직접 확인했나요/);
 assert.match(html,/<button[^>]+disabled=""[^>]*>인계했어요<\/button>/);
});
