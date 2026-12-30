import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';
import { requestScreen, stateMock, text } from './talk-fixture.mjs';

const careV2Mod = await fixture(`
import { CareSheet, useCareAct } from '@/v2/live/CareV2';
import { renderToStaticMarkup } from 'react-dom/server';
export { useCareAct };
export const renderSheet = (c) => renderToStaticMarkup(<CareSheet c={c} busy={false} onClose={() => {}} onAct={() => {}} />);
`, {
  'react': `export * from 'react'; export const useState = (init) => [typeof init === 'function' ? init() : init, () => {}]; export const useRef = (v) => ({ current: v });`,
  '@/api/care': `export const useCareDecision = () => ({ isPending: false, mutate: (args, callbacks) => globalThis.medTimeCalls.push({ args, callbacks }) });
    export const CHECK_LABEL = {}; export const MISSING_LABEL = {}; export const SAID_LABEL = '보호자가 마지막에 보낸 글';
    export const careDay = (c) => c.care_date ?? '2026-12-30';
    export const careSaid = () => null; export const careSaidShort = (s) => s; export const careWas = () => '';
    export const useCareRequests = () => ({ data: [] });`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/v2/live/OnState': `export const Fail = ({ children }) => <div>{children}</div>; export const LoadFail = () => null;`,
  '@/v2/live/ListRow': `export const ListRow = () => null;`,
  '@/v2/live/InboxV2': `export const Empty = () => null;`,
  '@/v2/live/media': `export const Face = () => null; export const useClassId = () => null; export const useKidPhotos = () => () => null;`,
  '@/v2/live/useSheetDrag': `export const useSheetDrag = () => ({ close: () => {}, grab: null, leave: () => {} });`,
  '@/components/useSheetBack': `export const useSheetBack = () => {};`,
  '@/api/requests': `export const useRequest = () => ({ data: { messages: [{ id: 1, sender_type: 'user', sender_role: 'parent', body: '점심 뒤 시럽 2ml 먹여 주세요', created_at: '2026-12-30T10:00:00+09:00' }] } });`,
});

const sectionSource = readFileSync('src/features/care/CareSection.tsx', 'utf8') + '\nexport { GiveSheet };\n';
const { GiveSheet } = await fixture(sectionSource, {
  '@/api/care': `export const MISSING_LABEL = {}; export const SAID_LABEL = '보호자가 마지막에 보낸 글';
    export const careDay = (c) => c.care_date ?? '2026-12-30';
    export const careByDay = () => ({ now: [], past: [], next: [] });
    export const careSaid = () => null; export const careSaidShort = (s) => s; export const careWas = () => '';
    export const useCareRequests = () => ({ data: [] });
    export const useCareDecision = () => ({ isPending: false, mutate: () => {} });`,
  '@/api/requests': `export const useRequest = () => ({ data: { care: { medication_name: '시럽', medication_dose: '2ml', medication_time: '점심 뒤' }, messages: [] } });`,
  '@/components/Button': `export const Button = ({ children }) => <button>{children}</button>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => <div>{children}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/Sheet': `export const Sheet = ({ open, children }) => open ? <div>{children}</div> : null;`,
  '@/v2/live/CareV2': `export const careWasLine = () => '';`,
  '@/domain/notes': `export const dateLabel = (d) => d; export const todayKST = () => '2026-12-30';`,
});

const { RequestThread } = await requestScreen();

const baseMed = {
  id: 'm1',
  type: 'medication',
  title: '점심 뒤 시럽 2ml 먹여 주세요',
  status: 'assigned',
  status_label: '확인함',
  next_action: 'complete',
  version: 1,
  unregistered_pickup: false,
  medication_name: '시럽',
  medication_dose: '2ml',
  medication_time: '점심 뒤',
  missing_fields: [],
  care_date: '2026-12-30',
  created_at: '2026-12-30T10:00:00+09:00',
  updated_at: '2026-12-30T10:05:00+09:00',
  child_name: '하늘',
};

test('[TEST] 담임 투약 시트는 한 번에 완료하는 길을 유지하고 실제 시각 적기 단추를 따로 둬요', () => {
  const html = careV2Mod.renderSheet(baseMed);
  assert.doesNotMatch(html, /<button[^>]+disabled=""[^>]*>투약 완료 기록<\/button>/);
  assert.match(html, /\+ 실제 먹인 시각 적기/);
  assert.doesNotMatch(html, /type="time"/);
});

test('[TEST] useCareAct는 실제 먹인 시각과 한 줄 결과를 넘기고 비우면 생략해요', () => {
  globalThis.medTimeCalls = [];
  const { act } = careV2Mod.useCareAct();
  act(baseMed, 'complete', undefined, {
    done: () => {}, stale: () => {}, actual_time: '12:40', actual_at: '2026-12-30T12:40:00+09:00', result_line: '잘 먹었어요',
  });
  globalThis.medTimeCalls[0].callbacks.onSettled();
  act(baseMed, 'complete', undefined, { done: () => {}, stale: () => {} });
  assert.equal(globalThis.medTimeCalls[0].args.actual_time, '12:40');
  assert.equal(globalThis.medTimeCalls[0].args.actual_date, baseMed.care_date);
  assert.equal(globalThis.medTimeCalls[0].args.result_line, '잘 먹었어요');
  assert.equal(globalThis.medTimeCalls[1].args.actual_time, undefined);
  assert.equal(globalThis.medTimeCalls[1].args.result_line, undefined);
});

test('[TEST] 담임 완료 시트는 누른 시각 대신 실제 먹인 시각을 보이고 미기록이면 시각을 꾸며내지 않아요', () => {
  const withTime = careV2Mod.renderSheet({
    ...baseMed,
    status: 'completed',
    status_label: '투약 완료',
    next_action: null,
    completed_at: '2026-12-30T13:15:00+09:00',
    actual_time: '12:40', actual_at: '2026-12-30T12:40:00+09:00',
    result_line: '12:40에 투약했어요',
  });
  assert.match(withTime, /12:40 투약 완료/);
  assert.match(withTime, /12:40에 투약했어요/);
  assert.doesNotMatch(withTime, /13:15/);

  const withoutTime = careV2Mod.renderSheet({
    ...baseMed,
    status: 'completed',
    status_label: '완료',
    next_action: null,
    completed_at: '2026-12-30T13:15:00+09:00',
    actual_time: null,
    result_line: '투약 완료 처리했어요',
  });
  assert.match(withoutTime, /완료/);
  assert.doesNotMatch(withoutTime, /13:15/);
});

test('[TEST] 원장 투약 시트는 선택 입력으로 실제 먹인 시각 칸을 보여요', () => {
  const html = renderToStaticMarkup(createElement(GiveSheet, {
    c: baseMed, busy: false, line: '', setLine: () => {}, actualTime: '12:40', setActualTime: () => {},
    onClose: () => {}, onDone: () => {}, onMissed: () => {},
  }));
  assert.match(html, /실제 먹인 시각/);
  assert.match(html, /type="time"/);
  assert.match(html, /value="12:40"/);
});

test('[TEST] 보호자 화면은 완료 단계와 되돌리기 안내에 누른 시각 대신 실제 먹인 시각을 보여요', () => {
  globalThis.talk = {
    index: 0,
    states: [],
    detail: {
      request: {
        id: 'm1', type: 'medication', title: '시럽 부탁', status: 'completed', status_label: '투약 완료',
        missing_fields: [], created_at: '2026-12-30T10:00:00+09:00', updated_at: '2026-12-30T13:15:00+09:00',
      },
      messages: [{ id: 1, sender_type: 'user', sender_role: 'parent', body: '시럽', created_at: '2026-12-30T10:00:00+09:00' }],
      timeline: [
        { label: '접수됨', at: '2026-12-30T10:00:00+09:00', stage: 'received' },
        { label: '투약 완료', at: '2026-12-30T13:15:00+09:00', stage: 'closed' },
      ],
      care: {
        version: 1, medication_name: '시럽', medication_dose: '2ml', medication_time: '점심 뒤',
        missing_fields: [], confirmed_at: '2026-12-30T10:05:00+09:00', completed_at: '2026-12-30T13:15:00+09:00',
        actual_time: '12:40', actual_at: '2026-12-30T12:40:00+09:00', result_line: '12:40에 투약했어요',
      },
    },
  };
  const completedHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(RequestThread, { requestId: 'm1' })));
  assert.match(completedHtml, /12:40/);
  assert.doesNotMatch(completedHtml, /13:15/);

  globalThis.talk = {
    index: 0,
    states: [],
    detail: {
      ...globalThis.talk.detail,
      request: { ...globalThis.talk.detail.request, status: 'assigned', status_label: '확인함' },
      care: {
        ...globalThis.talk.detail.care,
        completed_at: null,
        actual_time: null,
        result_line: null,
        undone: { reason_text: '시각 정정', at: '2026-12-30T13:20:00+09:00', actual_time: '12:40', actual_at: '2026-12-30T12:40:00+09:00' },
      },
    },
  };
  const undoneHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(RequestThread, { requestId: 'm1' })));
  assert.match(undoneHtml, /12:40 투약 완료 표시를 되돌렸어요\./);
});
