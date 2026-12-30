import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { default: Buddy } = await fixture(`export { default } from '@/v2/parent/BuddyV2';`, {
  react: `export * from 'react'; export const useState = v => globalThis.hooks.state(v), useRef = v => globalThis.hooks.ref(v), useEffect = () => {}, useLayoutEffect = () => {}, useMemo = f => f();`,
  '@tanstack/react-query': `export const useQuery = (opts) => (globalThis.queryFn ? globalThis.queryFn(opts) : ({ data: undefined, isPending: false, isError: false })); export const useMutation = () => ({}); export const useQueryClient = () => ({ getQueryData: () => undefined });`,
  'react-router': 'export const useSearchParams = () => [new URLSearchParams(globalThis.params ?? "")];',
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
  '@/api/notes': 'export const useNoteReply = () => ({});',
  '@/api/requests': `export const TYPE_LABEL = { inquiry: "문의", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" }, useMyRequests = () => ({ data: { items: globalThis.myRequests ?? [] } }), usePickupGuardians = () => ({}), useCreateRequest = () => ({ mutate: () => {} }); export const addToSent = () => {};`,
  '@/api/staff': 'export const kstDate = () => "2026-12-30";',
  '@/features/parent/RequestDetailPage': `export const RequestThread = (props) => { globalThis.openedThread = props; return null; };`,
  '@/v2/parent/data': `export const useChild = () => ({ child: globalThis.child ?? { id: "c1", display_name: "하늘" }, kids: globalThis.kids ?? [{ id: "c1", display_name: "하늘" }], pick: (id) => { globalThis.pickedKid = id; } }), useNotesOn = () => ({}), md = x => x.replace(/^\\d{4}-(\\d{2})-(\\d{2})$/, (_, m, d) => Number(m) + "월 " + Number(d) + "일"), ro = x => x, isOpen = () => true, BUDDY = "";`,
  '@/v2/parent/BuddyFound': 'export const dayFull = x => x, dayName = x => x, spans = x => x.join(), Found = () => null, remainingLine = () => "";',
  '@/v2/parent/careDays': 'export const readDays = async () => null, daysOf = () => ["2026-12-30"], whenOf = () => ({}), changedLine = () => "", DayPick = () => null, ClosedNote = () => null;',
  '@/v2/parent/ParentV2Layout': 'export const Ic = { up: null };',
  '@/v2/parent/OrgCall': 'export const OrgCallCard = () => null;',
  '@/v2/parent/Todo': `const ENDED = new Set(["rejected", "cancelled"]); export const statusKind = (r) => ENDED.has(r.status) ? "off" : r.status === "completed" ? "done" : r.next_action ? "me" : "wait";`,
});

const nodes = (e) => (!e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)]);
const find = (e, pred) => nodes(e).find(pred);
const findAll = (e, pred) => nodes(e).filter(pred);
const textOf = (e) => (!e && e !== 0 ? '' : typeof e === 'string' || typeof e === 'number' ? String(e) : Array.isArray(e) ? e.map(textOf).join('') : typeof e === 'object' ? textOf(e.props?.children) : '');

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
        return (slots[n] ??= { current: v });
      },
    };
    return Component(props);
  };
}

function reset(overrides = {}) {
  globalThis.params = overrides.params ?? '';
  globalThis.child = overrides.child ?? { id: 'c1', display_name: '하늘' };
  globalThis.kids = overrides.kids ?? [{ id: 'c1', display_name: '하늘' }];
  globalThis.myRequests = overrides.myRequests ?? [];
  globalThis.details = overrides.details ?? {};
  globalThis.openedThread = undefined;
  globalThis.pickedKid = undefined;
  globalThis.queryFn = ({ queryKey }) => {
    if (queryKey[0] === 'request') {
      const d = globalThis.details[queryKey[1]];
      return { data: d, isPending: false, isError: false };
    }
    return { data: undefined, isPending: false, isError: false };
  };
}

const currentCard = (tree) => find(tree, (n) => n.props?.request && n.props?.onOpen && Array.isArray(n.props?.others));

test('[TEST] 진행 중 요청이 없거나 끝난 요청만 있으면 현재 요청 카드를 그리지 않아요', () => {
  reset({
    myRequests: [
      { id: 'r-done', child_id: 'c1', type: 'medication', title: '어제 약', status: 'completed', status_label: '완료', updated_at: '2026-12-29T10:00:00+09:00', next_action: null, hold_until: null },
      { id: 'r-rej', child_id: 'c1', type: 'pickup', title: '취소한 하원', status: 'rejected', status_label: '취소됨', updated_at: '2026-12-30T09:00:00+09:00', next_action: null, hold_until: null },
      { id: 'r-can', child_id: 'c1', type: 'pickup', title: '취소 요청', status: 'cancelled', status_label: '취소됨', updated_at: '2026-12-30T09:30:00+09:00', next_action: null, hold_until: null },
    ],
  });
  const tree = runner(Buddy)();
  assert.equal(currentCard(tree), undefined);

  reset({ myRequests: [] });
  assert.equal(currentCard(runner(Buddy)()), undefined);
});

test('[TEST] 고른 아이의 진행 중 요청에서 보낸 글, 상태, 한글화된 돌봄 칸, 선생님 답장을 보여 줘요', () => {
  const req = {
    id: 'r-pick',
    child_id: 'c1',
    type: 'pickup',
    title: '오늘 할머니가 일찍 데리러 가요',
    status: 'assigned',
    status_label: '선생님 확인함',
    care_date: '2026-12-30',
    updated_at: '2026-12-30T09:00:00+09:00',
    next_action: null,
    hold_until: null,
  };
  reset({
    myRequests: [req],
    details: {
      'r-pick': {
        request: { ...req, body: '오늘 오후 4시 30분에 할머니가 데리러 가요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00' },
        care: {
          version: 1,
          care_date: '2026-12-30',
          pickup_name: '김미영',
          pickup_relation: 'grandparent',
          pickup_time: '16:30:00',
          unregistered_pickup: false,
          missing_fields: [],
          confirmed_at: null,
          completed_at: null,
        },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '오늘 오후 4시 30분에 할머니가 데리러 가요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '네, 4시 30분에 맞춰 준비할게요.', created_at: '2026-12-30T08:30:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const cardEl = currentCard(runner(Buddy)());
  assert.ok(cardEl, '현재 보낸 요청 카드가 보여야 해요');
  const cardInner = runner(cardEl.type, cardEl.props)();
  const text = textOf(cardInner);
  assert.match(text, /오늘 오후 4시 30분에 할머니가 데리러 가요\./);
  assert.match(text, /선생님 확인함/);
  assert.match(text, /12월 30일/);
  assert.match(text, /김미영/);
  assert.match(text, /조부모|할머니|할아버지/);
  assert.doesNotMatch(text, /grandparent/);
  assert.match(text, /16:30/);
  assert.doesNotMatch(text, /16:30:00/);
  assert.match(text, /네, 4시 30분에 맞춰 준비할게요\./);
});

test('[TEST] 아이가 둘이면 고른 아이 요청만 보이고 다른 아이 요청은 섞이지 않아요', () => {
  const kids = [{ id: 'c1', display_name: '바다' }, { id: 'c2', display_name: '노을' }];
  reset({
    kids,
    child: kids[1],
    myRequests: [
      { id: 'r-bada', child_id: 'c1', type: 'medication', title: '바다 감기약', status: 'received', status_label: '접수됨', care_date: '2026-12-30', updated_at: '2026-12-30T11:00:00+09:00', next_action: null, hold_until: null },
      { id: 'r-null', child_id: null, type: 'inquiry', title: '아이 미지정 글', status: 'received', status_label: '접수됨', updated_at: '2026-12-30T12:00:00+09:00', next_action: null, hold_until: null },
      { id: 'r-noeul', child_id: 'c2', type: 'pickup', title: '노을 하원 요청', status: 'received', status_label: '접수됨', care_date: '2026-12-30', updated_at: '2026-12-30T09:00:00+09:00', next_action: null, hold_until: null },
    ],
  });
  const cardEl = currentCard(runner(Buddy)());
  assert.ok(cardEl);
  assert.equal(cardEl.props.request.id, 'r-noeul');
  assert.deepEqual(cardEl.props.others, []);
});

test('[TEST] 진행 중 요청이 둘이면 보호자 차례/되물은 요청을 먼저 보이고 나머지는 접어서 보여 줘요', () => {
  const rWait = { id: 'r-wait', child_id: 'c1', type: 'medication', title: '오늘 시럽 약', status: 'assigned', status_label: '확인함', care_date: '2026-12-30', updated_at: '2026-12-30T11:00:00+09:00', next_action: null, hold_until: null };
  const rAsked = { id: 'r-asked', child_id: 'c1', type: 'inquiry', title: '준비물 문의', status: 'needs_info', status_label: '추가 확인 필요', updated_at: '2026-12-30T08:00:00+09:00', next_action: '답장하기', hold_until: null };
  reset({ myRequests: [rWait, rAsked] });
  const cardEl = currentCard(runner(Buddy)());
  assert.ok(cardEl);
  assert.equal(cardEl.props.request.id, 'r-asked');
  assert.deepEqual(cardEl.props.others.map((o) => o.id), ['r-wait']);
  const cardInner = runner(cardEl.type, cardEl.props)();
  assert.match(textOf(cardInner), /진행 중인 다른 요청 1건/);
});

test('[TEST] 고치기/취소하기/답장하기가 RequestThread를 열고 새로 말하기는 카드를 닫아요', () => {
  const req = { id: 'r-med', child_id: 'c1', type: 'medication', title: '감기 시럽', status: 'assigned', status_label: '확인함', care_date: '2026-12-30', updated_at: '2026-12-30T09:00:00+09:00', next_action: null, hold_until: null };
  reset({
    myRequests: [req],
    details: {
      'r-med': {
        request: { ...req, body: '점심 먹고 5ml 먹여 주세요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00' },
        care: { version: 1, care_date: '2026-12-30', medication_name: '감기 시럽', medication_dose: '5ml', medication_time: '점심 먹은 뒤', unregistered_pickup: false, missing_fields: [], confirmed_at: null, completed_at: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '점심 먹고 5ml 먹여 주세요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '냉장 보관할까요?', created_at: '2026-12-30T08:10:00+09:00' },
        ],
        timeline: [],
      },
    },
  });

  const render = runner(Buddy);
  let tree = render();
  assert.ok(find(tree, (n) => n.type === 'button' && textOf(n) === '다른 내용 새로 말하기'), '새로 말하기 단추가 바로 보여야 해요');
  assert.ok(find(tree, (n) => n.type === 'input' && n.props?.['aria-label'] === '유치온 친구에게 말하기'), '입력창이 바로 보여야 해요');

  for (const [label, expected] of [['고치기', 'edit'], ['취소하기', 'cancel'], ['답장하기', 'reply'], ['답장과 대화 보기', undefined]]) {
    const r = runner(Buddy);
    const t = r();
    const cardEl = currentCard(t);
    const inner = runner(cardEl.type, cardEl.props)();
    const btn = find(inner, (n) => n.type === 'button' && textOf(n) === label);
    assert.ok(btn, `${label} 버튼이 있어야 해요`);
    btn.props.onClick();
    const after = r();
    const thread = find(after, (n) => n.props?.requestId === 'r-med');
    assert.ok(thread, `${label} 클릭 시 RequestThread가 열려야 해요`);
    assert.equal(thread.props.initialAction, expected);
  }

  // 새로 말하기를 누르면 현재 요청 카드가 닫힘
  find(tree, (n) => n.type === 'button' && textOf(n) === '다른 내용 새로 말하기').props.onClick();
  tree = render();
  assert.equal(currentCard(tree), undefined);
});
