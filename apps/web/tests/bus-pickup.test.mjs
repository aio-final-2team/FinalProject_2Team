import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';
import { requestScreen } from './talk-fixture.mjs';

const careV2Mod = await fixture(`
import { CareSheet, careWhat } from '@/v2/live/CareV2';
import { renderToStaticMarkup } from 'react-dom/server';
export { careWhat };
export const renderSheet = (c) => renderToStaticMarkup(<CareSheet c={c} busy={false} onClose={() => {}} onAct={() => {}} />);
`, {
  'react': `export * from 'react'; export const useState = (init) => [typeof init === 'function' ? init() : init, () => {}]; export const useRef = (v) => ({ current: v });`,
  '@/api/care': `export const useCareDecision = () => ({ isPending: false, mutate: () => {} });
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
  '@/api/requests': `export const useRequest = () => ({ data: { messages: [{ id: 1, sender_type: 'user', sender_role: 'parent', body: '오늘 버스로 하원시켜 주세요', created_at: '2026-12-30T10:00:00+09:00' }] } });`,
});

const sectionSource = readFileSync('src/features/care/CareSection.tsx', 'utf8') + '\nexport { ConfirmSheet, Original };\n';
const careSectionMod = await fixture(sectionSource, {
  '@/api/care': `export const MISSING_LABEL = {}; export const SAID_LABEL = '보호자가 마지막에 보낸 글';
    export const careDay = (c) => c.care_date ?? '2026-12-30';
    export const careByDay = (items) => ({ now: items, past: [], next: [], unknown: [] });
    export const careSaid = () => null; export const careSaidShort = (s) => s; export const careWas = () => '';
    export const useCareRequests = () => ({ data: globalThis.busDirectorItems ?? [], isLoading: false, isError: false });
    export const useCareDecision = () => ({ isPending: false, mutate: () => {} });`,
  '@/api/requests': `export const useRequest = () => ({ data: globalThis.busOriginalDetail });`,
  '@/components/Button': `export const Button = ({ children, lockedReason, disabled }) => <div>{lockedReason ? <span>{lockedReason}</span> : null}<button disabled={disabled || !!lockedReason}>{children}</button></div>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => <div>{children}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/Sheet': `export const Sheet = ({ open, children }) => open ? <div>{children}</div> : null;`,
  '@/v2/live/CareV2': `export const careWasLine = () => '';`,
  '@/domain/notes': `export const dateLabel = (d) => d; export const todayKST = () => '2026-12-30';`,
});

const { default: Buddy } = await fixture(`export { default } from '@/v2/parent/BuddyV2';`, {
  react: `export * from 'react'; export const useState = v => globalThis.hooks.state(v), useRef = v => globalThis.hooks.ref(v), useEffect = () => {}, useLayoutEffect = () => {}, useMemo = f => f();`,
  '@tanstack/react-query': 'export const useQuery = () => ({ isSuccess: true, data: globalThis.busData ?? { outbound_bus_assigned: false } }), useMutation = () => ({}), useQueryClient = () => ({ getQueryData: () => undefined });',
  'react-router': 'export const useSearchParams = () => [new URLSearchParams(globalThis.params)];',
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => Promise.resolve({});',
  '@/api/notes': 'export const useNoteReply = () => ({});',
  '@/api/requests': `export const TYPE_LABEL = {}, useMyRequests = () => ({}), usePickupGuardians = () => ({ data: [] }), useCreateRequest = () => ({ mutate: (v) => globalThis.busCreated.push(v) }); export const addToSent = () => {};`,
  '@/api/staff': 'export const kstDate = () => "2026-12-30";',
  '@/v2/parent/RequestThread': 'export const RequestThread = () => null;',
  '@/v2/parent/data': 'export const useChild = () => ({ child: { id: "c", display_name: "하늘" }, kids: [] }), useNotesOn = () => ({}), md = x => x, ro = x => x, isOpen = () => true, BUDDY = "";',
  '@/v2/parent/BuddyFound': 'export const dayFull = x => x, dayName = x => x, spans = x => x.join(), Found = () => null, remainingLine = () => "";',
  '@/v2/parent/careDays': `export const readDays = async () => null, daysOf = w => w.dates ?? (w.date ? [w.date] : ["2026-12-30"]), whenOf = x => ({ date: x.date }), changedLine = () => "", DayPick = () => null, ClosedNote = () => null;`,
  '@/v2/parent/ParentV2Layout': 'export const Ic = {};',
  '@/v2/parent/OrgCall': 'export const OrgCallCard = () => null;',
  '@/v2/parent/Todo': 'export const statusKind = () => "on";',
});

const { RequestThread } = await requestScreen();

const nodes = (e) => !e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)];
const find = (e, pred) => nodes(e).find(pred);
const button = (e, label) => find(e, (n) => n.type === 'button' && n.props.children === label);
function runner(Component, props = {}) {
  const slots = [];
  let index;
  return () => {
    index = 0;
    globalThis.hooks = {
      state(v) {
        const n = index++;
        if (!(n in slots)) slots[n] = typeof v === 'function' ? v() : v;
        return [slots[n], (x) => { slots[n] = typeof x === 'function' ? x(slots[n]) : x; }];
      },
      ref(v) {
        const n = index++;
        return slots[n] ??= { current: v };
      },
    };
    return Component(props);
  };
}
const draftNode = (e) => find(e, (n) => n.props?.onCare && n.props?.onSent);
const makeDraft = (p) => {
  globalThis.params = '?type=pickup&form=1';
  const n = draftNode(runner(Buddy)());
  return runner(n.type, { ...n.props, ...p });
};

const busAssigned = {
  id: 'b1', type: 'pickup', title: '통학버스 · 16:00', status: 'received', status_label: '접수됨', next_action: 'confirm',
  version: 1, unregistered_pickup: false, pickup_method: 'bus', bus_assigned: true,
  bus_route_name: '시연 버스(가상)', bus_stop_name: '가상 놀이터(가상)', pickup_time: '16:00',
  missing_fields: [], care_date: '2026-12-30', created_at: '2026-12-30T10:00:00+09:00', updated_at: '2026-12-30T10:00:00+09:00',
  child_name: '하늘',
};
const busUnassigned = { ...busAssigned, id: 'b2', bus_assigned: false, bus_route_name: null, bus_stop_name: null };

test('[TEST] 담임 시트는 배정된 버스 하원에 오경고를 띄우지 않고 미배정 버스는 확인 전 단추를 잠가요', () => {
  assert.equal(careV2Mod.careWhat(busAssigned), '통학버스 · 가상 놀이터(가상)');
  const okHtml = careV2Mod.renderSheet(busAssigned);
  assert.doesNotMatch(okHtml, /class="uband"/);
  assert.doesNotMatch(okHtml, /등록되지 않은 분/);
  assert.doesNotMatch(okHtml, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);

  const warnHtml = careV2Mod.renderSheet(busUnassigned);
  assert.match(warnHtml, /class="uband"/);
  assert.match(warnHtml, /하원 통학버스 배정이 없는 아이예요/);
  assert.doesNotMatch(warnHtml, /등록되지 않은 분/);
  assert.match(warnHtml, /<button[^>]+disabled=""[^>]*>확인했어요<\/button>/);
  assert.doesNotMatch(warnHtml, /<button[^>]+disabled=""[^>]*>거절<\/button>/);
});

test('[TEST] 원장 화면은 배정 버스에 경고를 띄우지 않고 미배정 버스는 빨간 칩과 잠금을 걸어요', () => {
  globalThis.busDirectorItems = [busAssigned];
  globalThis.busOriginalDetail = { care: busAssigned, messages: [{ sender_type: 'user', sender_role: 'parent', body: '버스로 하원' }] };
  const listOk = renderToStaticMarkup(createElement(careSectionMod.CareSection, { all: true }));
  assert.doesNotMatch(listOk, /하원 버스 미배정/);
  assert.doesNotMatch(listOk, /등록 안 된 분/);

  const confirmOk = renderToStaticMarkup(createElement(careSectionMod.ConfirmSheet, {
    c: busAssigned, busy: false, onClose: () => {}, onConfirm: () => {}, onReject: () => {},
  }));
  assert.doesNotMatch(confirmOk, /disabled=""[^>]*>확인했어요/);

  globalThis.busDirectorItems = [busUnassigned];
  globalThis.busOriginalDetail = { care: busUnassigned, messages: [{ sender_type: 'user', sender_role: 'parent', body: '버스로 하원' }] };
  const listWarn = renderToStaticMarkup(createElement(careSectionMod.CareSection, { all: true }));
  assert.match(listWarn, /하원 버스 미배정/);
  assert.doesNotMatch(listWarn, /등록 안 된 분/);

  const confirmWarn = renderToStaticMarkup(createElement(careSectionMod.ConfirmSheet, {
    c: busUnassigned, busy: false, onClose: () => {}, onConfirm: () => {}, onReject: () => {},
  }));
  assert.match(confirmWarn, /하원 통학버스 배정이 없는 아이예요/);
  assert.match(confirmWarn, /disabled=""[^>]*>확인했어요/);
});

test('[TEST] 묻고 전하기 확인 카드는 AI 제안을 직접 확인하고 글 속 낱말은 찾지 않아요', async () => {
  globalThis.busCreated = [];
  globalThis.busData = { outbound_bus_assigned: false };
  const withAi = makeDraft({ kind: 'pickup', body: '내일 16시에 하원해요', date: '2026-12-31', parsed: true, fill: { pickup_method: 'bus' } });
  const treeAi = withAi();
  assert.equal(find(treeAi, (n) => n.props?.['aria-label'] === '오는 분'), undefined);
  await button(treeAi, '보내기').props.onClick();
  assert.equal(globalThis.busCreated.length, 0);
  button(withAi(), '통학버스').props.onClick();
  await button(withAi(), '보내기').props.onClick();
  assert.equal(globalThis.busCreated[0].pickup_method, 'bus');

  const plainBusText = makeDraft({ kind: 'pickup', body: '오늘 16시 버스로 하원해요', date: '2026-12-30', parsed: true, fill: {} });
  const treePlain = plainBusText();
  assert.ok(find(treePlain, (n) => n.props?.['aria-label'] === '오는 분'));
  button(treePlain, '통학버스').props.onClick();
  const afterTap = plainBusText();
  assert.equal(find(afterTap, (n) => n.props?.['aria-label'] === '오는 분'), undefined);
  button(afterTap, '직접 하원').props.onClick();
  assert.ok(find(plainBusText(), (n) => n.props?.['aria-label'] === '오는 분'));
});

test('[TEST] 보호자 요청 상세는 버스 하원을 미등록 방문자처럼 안내하지 않고 미배정만 알려요', () => {
  globalThis.talk = {
    index: 0, states: [],
    detail: {
      request: { id: 'b1', type: 'pickup', title: '통학버스', status: 'received', status_label: '접수됨', missing_fields: [], created_at: '2026-12-30T10:00:00+09:00', updated_at: '2026-12-30T10:00:00+09:00' },
      messages: [{ id: 1, sender_type: 'user', sender_role: 'parent', body: '버스 하원', created_at: '2026-12-30T10:00:00+09:00' }],
      timeline: [],
      care: { version: 1, pickup_method: 'bus', bus_assigned: true, bus_stop_name: '가상 놀이터(가상)', unregistered_pickup: false, missing_fields: [], confirmed_at: null, completed_at: null },
    },
  };
  const okHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(RequestThread, { requestId: 'b1' })));
  assert.match(okHtml, /통학버스/);
  assert.doesNotMatch(okHtml, /등록되지 않은 분/);

  globalThis.talk = {
    index: 0, states: [],
    detail: {
      ...globalThis.talk.detail,
      care: { ...globalThis.talk.detail.care, bus_assigned: false, bus_stop_name: null },
    },
  };
  const warnHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(RequestThread, { requestId: 'b1' })));
  assert.match(warnHtml, /하원 통학버스 배정이 등록돼 있지 않아요/);
  assert.doesNotMatch(warnHtml, /등록되지 않은 분/);
});

test('[TEST] AI가 미리 고른 버스는 보호자가 방법을 직접 누르기 전에는 접수되지 않아요',async()=>{
 globalThis.busCreated=[];
 const draw=makeDraft({body:'[TEST] 통학버스로 하원해요',fill:{pickup_method:'bus'},date:'2026-12-30',parsed:true});
 await button(draw(),'보내기').props.onClick();
 await new Promise(setImmediate);
 assert.equal(globalThis.busCreated.length,0);
 button(draw(),'통학버스').props.onClick();
 await button(draw(),'보내기').props.onClick();
 await new Promise(setImmediate);
 assert.equal(globalThis.busCreated.length,1);
 assert.equal(globalThis.busCreated[0].pickup_method,'bus');
});
