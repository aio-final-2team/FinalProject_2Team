import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { default: Buddy, isPastRequest } = await fixture(
  `export { default } from '@/v2/parent/BuddyV2'; export { isPastRequest } from '@/v2/parent/requestState';`,
  {
    react: `export * from 'react'; export const useState = v => globalThis.hooks.state(v), useRef = v => globalThis.hooks.ref(v), useEffect = () => {}, useLayoutEffect = () => {}, useMemo = f => f();`,
    '@tanstack/react-query': `export const useQuery = (opts) => (globalThis.queryFn ? globalThis.queryFn(opts) : ({ data: undefined, isPending: false, isError: false })); export const useMutation = () => ({ mutate: () => {} }); export const useQueryClient = () => ({ getQueryData: () => undefined, invalidateQueries: (q) => { (globalThis.invalidated ??= []).push(q?.queryKey); } });`,
    'react-router': 'export const useSearchParams = () => [new URLSearchParams(globalThis.params ?? "")];',
    '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
    '@/api/notes': 'export const useNoteReply = () => ({});',
    '@/api/requests': `export const TYPE_LABEL = { inquiry: "문의", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" }, useMyRequests = () => ({ data: { items: globalThis.myRequests ?? [] } }), usePickupGuardians = () => ({}), useCreateRequest = () => ({ mutate: () => {} }); export const addToSent = () => {};`,
    '@/api/staff': 'export const kstDate = () => "2026-12-30";',
    '@/features/parent/RequestDetailPage': `export const RequestThread = (props) => { globalThis.openedThread = props; return null; };`,
    '@/v2/parent/data': `export const useChild = () => ({ child: globalThis.child ?? { id: "c1", display_name: "하늘" }, kids: globalThis.kids ?? [{ id: "c1", display_name: "하늘" }], pick: () => {} }), useNotesOn = () => ({}), useBookedConsults = () => ({ coming: [], start: () => null, isOver: (id) => !!(globalThis.overIds?.has(id)), loading: false }), md = x => x.replace(/^\\d{4}-(\\d{2})-(\\d{2})$/, (_, m, d) => Number(m) + "월 " + Number(d) + "일"), ro = x => x, isOpen = () => true, BUDDY = "";`,
    '@/v2/parent/BuddyFound': 'export const dayFull = x => x, dayName = x => x, spans = x => x.join(), Found = () => null, remainingLine = () => "";',
    '@/v2/parent/careDays': 'export const readDays = async () => null, daysOf = () => ["2026-12-30"], whenOf = () => ({}), changedLine = () => "", DayPick = () => null, ClosedNote = () => null;',
    '@/v2/parent/ParentV2Layout': 'export const Ic = { up: null };',
    '@/v2/parent/OrgCall': 'export const OrgCallCard = () => ({ type: "a", props: { href: "tel:0200009202", children: "원에 전화하기" } });',
    '@/v2/parent/Todo': `const ENDED = new Set(["rejected", "cancelled"]); export const statusKind = (r) => ENDED.has(r.status) ? "off" : r.status === "completed" ? "done" : r.next_action ? "me" : "wait";`,
  },
);

const { usePostMessage } = await fixture(`export { usePostMessage } from '@/api/requests';`, {
  '@tanstack/react-query': `export const useMutation = (opts) => opts; export const useQuery = () => ({}); export const useQueryClient = () => ({ invalidateQueries: (q) => { (globalThis.reqInvalidated ??= []).push(q?.queryKey); return Promise.resolve(); } });`,
  '@/api/client': `export class ApiError extends Error {}; export const api = () => Promise.resolve({}); export const uuid = () => "u";`,
  '@/api/stream': `export const useLiveStream = () => {};`,
});

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__useState ? globalThis.__useState(v) : [typeof v === 'function' ? v() : v, () => {}];
    export const useRef = (v) => globalThis.__useRef ? globalThis.__useRef(v) : { current: v };
    export const useEffect = () => {};`,
  '@tanstack/react-query': `export const useQuery = (opts) => {
    const k = opts.queryKey?.[0];
    if (k === 'ask-cards') return { data: opts.enabled ? (globalThis.__cards ?? []) : undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    if (k === 'v2-card') return { data: globalThis.__detail, isFetching: false, isLoading: false, isError: false, refetch: globalThis.__refetchDetail ?? (() => Promise.resolve()) };
    if (k === 'cards' && opts.queryKey?.[3] === 'assignee') return { data: opts.enabled ? globalThis.__mine : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    if (k === 'cards' && opts.queryKey?.[1] === 'detail') return { data: opts.enabled ? [] : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    return { data: undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
  };
  export const useQueryClient = () => ({ invalidateQueries: () => {} });`,
  '@/api/client': `export class ApiError extends Error {}; export const api = (url, init) => globalThis.__apiImpl(url, init);`,
  '@/api/reviews': `export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false, failed: false, refetch: () => {} });`,
  '@/api/staff': `export const useStaffAsk = () => ({});`,
  '@/app/session': `export const useSession = () => ({ user: { id: "t1", org_id: "o1", role: "teacher" }, role: "teacher" });`,
  '@/v2/live/ActionCards': `export const ActionCards = () => null;`,
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': `export const Chev = () => null; export const Send = () => null;`,
  '@/v2/live/OnState': `export const Facts = () => null;`,
  '@/v2/live/media': `export const useClassId = () => "c1"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;`,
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

function askRunner(Component, props = {}) {
  const slots = [];
  let idx;
  return () => {
    idx = 0;
    globalThis.__useState = (v) => {
      const n = idx++;
      if (!(n in slots)) slots[n] = typeof v === 'function' ? v() : v;
      return [slots[n], (x) => { slots[n] = typeof x === 'function' ? x(slots[n]) : x; }];
    };
    globalThis.__useRef = (v) => {
      const n = idx++;
      return (slots[n] ??= { current: v });
    };
    try { return Component(props); } finally { globalThis.__useState = undefined; globalThis.__useRef = undefined; }
  };
}

function reset(overrides = {}) {
  globalThis.params = overrides.params ?? '';
  globalThis.child = overrides.child ?? { id: 'c1', display_name: '하늘' };
  globalThis.kids = overrides.kids ?? [{ id: 'c1', display_name: '하늘' }];
  globalThis.myRequests = overrides.myRequests ?? [];
  globalThis.details = overrides.details ?? {};
  globalThis.notifications = overrides.notifications ?? [];
  globalThis.overIds = overrides.overIds ?? new Set();
  globalThis.invalidated = [];
  globalThis.queryFn = ({ queryKey }) => {
    if (queryKey[0] === 'request') return { data: globalThis.details[queryKey[1]], isPending: false, isError: false };
    if (queryKey[0] === 'notifications') return { data: { items: globalThis.notifications, total: globalThis.notifications.length }, isPending: false, isError: false };
    return { data: undefined, isPending: false, isError: false };
  };
}

const currentCard = (tree) => find(tree, (n) => n.props?.request && n.props?.onOpen && Array.isArray(n.props?.others));
const hasCall = (tree) => findAll(tree, (n) => n.props?.href === 'tel:0200009202' || n.type?.name === 'OrgCallCard' || n.type?.name === 'RequestReading').length;

test('[TEST] R1: 상세 응답에 next_action이 없어도 미확인 민원이 펼쳐진 채 파란 칩과 답장 확인하기를 유지하고 급한 민원 답장 아래 전화 안내를 띄우지 않아요', () => {
  const req = {
    id: 'r-comp',
    child_id: 'c1',
    type: 'complaint',
    title: '미끄럼틀 안전 문제',
    status: 'sent_or_booked',
    status_label: '답변 도착',
    urgent: true,
    next_action: '답변을 확인해 주세요',
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({
    myRequests: [req],
    details: {
      'r-comp': {
        // 실제 서버 RequestView: next_action과 urgent가 없다
        request: {
          id: 'r-comp',
          type: 'complaint',
          title: '미끄럼틀 안전 문제',
          status: 'sent_or_booked',
          status_label: '답변 도착',
          body: '미끄럼틀 볼트가 풀려 있어요.',
          missing_fields: [],
          parent_confirmed_at: null,
          created_at: '2026-12-30T08:00:00+09:00',
          updated_at: '2026-12-30T09:00:00+09:00',
          hold_until: null,
        },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '미끄럼틀 볼트가 풀려 있어요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '바로 점검하고 안전 조치를 마쳤어요.', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const cardEl = currentCard(runner(Buddy)());
  assert.ok(cardEl);
  const inner = runner(cardEl.type, cardEl.props)();
  assert.ok(find(inner, (n) => n.type === 'button' && n.props?.['aria-expanded'] === true), '미확인 민원은 상세 응답 뒤에도 펼쳐져 있어야 해요');
  assert.ok(find(inner, (n) => typeof n.props?.className === 'string' && n.props.className.includes('pill now')), '파란 상태 칩(pill now)을 유지해야 해요');
  assert.ok(find(inner, (n) => n.type === 'button' && textOf(n) === '답장 확인하기'), '답장 확인하기 단추가 보여야 해요');
  assert.equal(hasCall(inner), 0, '이미 답장이 온 급한 민원 아래에 전화 안내를 띄우지 않아야 해요');
  assert.doesNotMatch(textOf(inner), /답을 기다리지 말고 전화해 주세요/);
});

test('[TEST] R3: 급한 되물음(needs_info)은 상세 응답 뒤에도 전화 안내를 띄우지 않아요', () => {
  const req = {
    id: 'r-ask-back',
    child_id: 'c1',
    type: 'inquiry',
    title: '열이 나요',
    status: 'needs_info',
    status_label: '정보가 더 필요해요',
    urgent: true,
    next_action: '정보를 더 알려 주세요',
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({
    myRequests: [req],
    details: {
      'r-ask-back': {
        request: {
          id: 'r-ask-back',
          type: 'inquiry',
          title: '열이 나요',
          status: 'needs_info',
          status_label: '정보가 더 필요해요',
          body: '열이 나는 것 같아요.',
          missing_fields: [],
          parent_confirmed_at: null,
          created_at: '2026-12-30T08:50:00+09:00',
          updated_at: '2026-12-30T09:00:00+09:00',
          hold_until: null,
        },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '열이 나는 것 같아요.', created_at: '2026-12-30T08:50:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '아침에 체온이 몇 도였나요?', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const cardEl = currentCard(runner(Buddy)());
  const inner = runner(cardEl.type, cardEl.props)();
  assert.ok(find(inner, (n) => n.type === 'button' && n.props?.['aria-expanded'] === true));
  assert.equal(hasCall(inner), 0, '선생님이 되물은 급한 글에 전화 안내가 뜨면 안 돼요');
});

test('[TEST] R2: 답을 못 받은 급한 글이 이미 답 온 급한 문의보다 앞에 오고, 답 온 급한 문의는 일반 대기보다 앞에 오되 전화 안내를 띄우지 않아요', () => {
  const waitingUrgent = {
    id: 'r-wait-urgent',
    child_id: 'c1',
    type: 'inquiry',
    title: '아이가 넘어져서 피가 나요',
    status: 'escalated',
    status_label: '원장님 확인 중',
    urgent: true,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T08:45:00+09:00',
  };
  const answeredUrgent = {
    id: 'r-ans-urgent',
    child_id: 'c1',
    type: 'inquiry',
    title: '아침에 열이 났어요',
    status: 'sent_or_booked',
    status_label: '답변 도착',
    urgent: true,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T08:55:00+09:00',
  };
  const normalMed = {
    id: 'r-med',
    child_id: 'c1',
    type: 'medication',
    title: '비염약',
    status: 'assigned',
    status_label: '선생님 확인 완료',
    care_date: '2026-12-30',
    urgent: false,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({
    myRequests: [answeredUrgent, waitingUrgent, normalMed],
    notifications: [{ id: 1, request_id: 'r-ans-urgent', read_at: null }],
  });
  const top1 = currentCard(runner(Buddy)());
  assert.equal(top1?.props.request.id, 'r-wait-urgent', '아직 답을 못 받은 급한 글이 답 온 급한 글보다 앞에 와야 해요');
  const top1Inner = runner(top1.type, top1.props)();
  assert.ok(hasCall(top1Inner) > 0, '답을 못 받은 급한 글은 전화 안내가 보여야 해요');

  // 급한 대기 글이 없고 답 온 급한 문의 + 최신 일반 투약만 있으면 답 온 글이 앞에 오고 전화 안내는 없어요
  reset({
    myRequests: [normalMed, answeredUrgent],
    notifications: [{ id: 1, request_id: 'r-ans-urgent', read_at: null }],
    details: {
      'r-ans-urgent': {
        request: { id: 'r-ans-urgent', type: 'inquiry', title: '아침에 열이 났어요', status: 'sent_or_booked', status_label: '답변 도착', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:30:00+09:00', updated_at: '2026-12-30T08:55:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '아침에 열이 났어요', created_at: '2026-12-30T08:30:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '열은 정상으로 돌아왔어요.', created_at: '2026-12-30T08:55:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const top2 = currentCard(runner(Buddy)());
  assert.equal(top2?.props.request.id, 'r-ans-urgent', '답이 온 글이 일반 대기 요청보다 앞에 와야 해요');
  const top2Inner = runner(top2.type, top2.props)();
  assert.match(textOf(top2Inner), /열은 정상으로 돌아왔어요\./);
  assert.equal(hasCall(top2Inner), 0, '이미 답이 온 급한 문의에는 전화 안내를 띄우지 않아야 해요');
});

test('[TEST] R7: ?type=consultation, ?type=inquiry, ?prev=... 진입 시 기존 요청 카드가 끼어들지 않아요', () => {
  const med = {
    id: 'r-med',
    child_id: 'c1',
    type: 'medication',
    title: '감기 시럽',
    status: 'assigned',
    status_label: '선생님 확인 완료',
    care_date: '2026-12-30',
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  for (const params of ['?type=consultation', '?type=inquiry', '?type=inquiry&prev=r-old', '?prev=r-old']) {
    reset({ params, myRequests: [med] });
    const tree = runner(Buddy)();
    assert.equal(currentCard(tree), undefined, `${params}: 기존 투약 카드가 끼어들면 안 돼요`);
  }
});

test('[TEST] R6: usePostMessage 성공 시 상세와 함께 my-requests 목록 캐시도 무효화해요', async () => {
  globalThis.reqInvalidated = [];
  const mut = usePostMessage('r-inq-1');
  await mut.onSuccess();
  assert.ok(globalThis.reqInvalidated.some((k) => k?.[0] === 'request' && k?.[1] === 'r-inq-1'));
  assert.ok(globalThis.reqInvalidated.some((k) => k?.[0] === 'my-requests'), 'my-requests 캐시도 무효화해야 해요');
});

test('[TEST] R4: AI 분류 중(received/classified) 문의·민원에는 전화 안내를 띄우고 일반 투약에는 붙이지 않아요', () => {
  for (const [type, status, wantCall] of [
    ['inquiry', 'received', true],
    ['complaint', 'classified', true],
    ['medication', 'received', false],
    ['pickup', 'received', false],
  ]) {
    reset({
      myRequests: [{
        id: `r-${type}-${status}`,
        child_id: 'c1',
        type,
        title: '방금 보낸 글',
        status,
        status_label: '접수됨',
        care_date: type === 'medication' || type === 'pickup' ? '2026-12-30' : null,
        urgent: false,
        next_action: null,
        hold_until: null,
        updated_at: '2026-12-30T09:00:00+09:00',
      }],
    });
    const cardEl = currentCard(runner(Buddy)());
    assert.ok(cardEl);
    const inner = runner(cardEl.type, cardEl.props)();
    assert.equal(hasCall(inner) > 0, wantCall, `${type}/${status}: 전화 안내 노출=${wantCall}`);
  }
});

test('[TEST] R5: 지금 진행 중인 확정 상담은 시작 시각이 지나도 끝 시각 전이면 사라지지 않아요', () => {
  const started10mAgo = new Date(Date.now() - 10 * 60_000).toISOString();
  const ongoing = {
    id: 'r-con-live',
    child_id: 'c1',
    type: 'consultation',
    title: '화상 상담',
    status: 'sent_or_booked',
    status_label: '예약 확정',
    consult_start: started10mAgo,
    next_action: null,
    hold_until: null,
    updated_at: started10mAgo,
  };
  const ended = { ...ongoing, id: 'r-con-over', title: '끝난 상담' };

  reset({ myRequests: [ongoing, ended], overIds: new Set(['r-con-over']) });
  const cardEl = currentCard(runner(Buddy)());
  assert.equal(cardEl?.props.request.id, 'r-con-live', '진행 중인 확정 상담은 카드에 남아야 해요');
  assert.deepEqual(cardEl?.props.others, [], '끝난 상담은 빠져야 해요');

  // fallback(consultOver 미전달): 시작 10분 경과는 유지, 2시간 경과는 지난 상담
  assert.equal(isPastRequest(ongoing, { unread: new Set(), now: Date.now() }), false);
  const oldConsult = { ...ongoing, consult_start: new Date(Date.now() - 120 * 60_000).toISOString() };
  assert.equal(isPastRequest(oldConsult, { unread: new Set(), now: Date.now() }), true);
});

test('[TEST] R9: 409 SLOT_TAKEN 뒤 남은 후보가 1개 있어도 윗줄이 다른 시간을 다시 제안했어요로 바뀌어요', async () => {
  const p1 = { start: '2026-12-31T01:00:00Z', end: '2026-12-31T01:30:00Z' };
  const p2 = { start: '2026-12-31T02:00:00Z', end: '2026-12-31T02:30:00Z' };
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }])) };
  globalThis.__cards = [{ id: 'c0', kind: 'consult_slots', child_name: '하늘', title: '상담' }];
  globalThis.__mine = 2;
  globalThis.__detail = {
    card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
    request: { id: 'req-1', status: 'awaiting_review' },
    parent_choices: [{ slot_id: 7, period: p1, room: '상담실' }, { slot_id: 8, period: p2, room: '상담실' }],
    requested_mode: null,
    director_instruction: null,
  };
  globalThis.__apiImpl = async () => { const e = new Error('그 시간은 이미 찼어요.'); e.status = 409; e.code = 'SLOT_TAKEN'; throw e; };
  globalThis.__refetchDetail = async () => {
    globalThis.__detail = {
      ...globalThis.__detail,
      card: { ...globalThis.__detail.card, version: 3 },
      request: { id: 'req-1', status: 'needs_info' },
      parent_choices: [{ slot_id: 8, period: p2, room: '상담실' }],
    };
  };

  const root = AskV2();
  const taskEl = find(root, (n) => Array.isArray(n.props?.tasks) && n.props.tasks.includes('consult'));
  const taskTree = taskEl.type(taskEl.props);
  const choiceEl = find(taskTree, (n) => typeof n.type === 'function' && n.props?.row?.id === 'c0');
  const r = askRunner(choiceEl.type, choiceEl.props);
  find(r(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정').props.onClick();
  for (let i = 0; i < 8; i++) await Promise.resolve();
  const afterTxt = textOf(r());
  assert.match(afterTxt, /다른 시간을 다시 제안했어요/, '윗줄이 재제안 안내로 바뀌어야 해요');
  assert.doesNotMatch(afterTxt, /보호자가 고른 시간을 확정해 주세요/, '옛 확정 요청 문구가 남으면 안 돼요');
  assert.match(afterTxt, /보호자에게 다른 상담 시간을 다시 제안했어요/);
});

test('[TEST] R1·R2·R4 경계: 확인 끝난 급한 민원·확정된 급한 상담은 전화 안내가 없고, 급한 received 문의는 전화 카드가 한 번만 떠요', () => {
  const confirmedComp = {
    id: 'r-comp-done',
    child_id: 'c1',
    type: 'complaint',
    title: '확인 끝난 급한 민원',
    status: 'sent_or_booked',
    status_label: '확인함 · 선생님이 마무리하고 있어요',
    urgent: true,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({
    myRequests: [confirmedComp],
    details: {
      'r-comp-done': {
        request: { id: 'r-comp-done', type: 'complaint', title: '확인 끝난 급한 민원', status: 'sent_or_booked', status_label: '확인함 · 선생님이 마무리하고 있어요', missing_fields: [], parent_confirmed_at: '2026-12-30T09:05:00+09:00', created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T09:05:00+09:00', hold_until: null },
        messages: [{ id: 1, sender_type: 'user', sender_role: 'teacher', body: '조치 완료했어요.', created_at: '2026-12-30T09:00:00+09:00' }],
        timeline: [],
      },
    },
  });
  const c1 = currentCard(runner(Buddy)());
  const in1 = runner(c1.type, c1.props)();
  assert.ok(find(in1, (n) => n.type === 'button' && n.props?.['aria-expanded'] === false));
  assert.equal(find(in1, (n) => n.type === 'button' && textOf(n) === '답장 확인하기'), undefined);
  assert.equal(hasCall(in1), 0);

  const urgentConsult = {
    id: 'r-con-urg',
    child_id: 'c1',
    type: 'consultation',
    title: '급한 확정 상담',
    status: 'sent_or_booked',
    status_label: '예약 확정',
    consult_start: new Date(Date.now() + 3600_000).toISOString(),
    urgent: true,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({ myRequests: [urgentConsult] });
  const c2 = currentCard(runner(Buddy)());
  assert.equal(hasCall(runner(c2.type, c2.props)()), 0);

  const urgentReading = {
    id: 'r-inq-urg-rec',
    child_id: 'c1',
    type: 'inquiry',
    title: '피가 나요',
    status: 'received',
    status_label: '접수됨',
    urgent: true,
    next_action: null,
    hold_until: null,
    updated_at: '2026-12-30T09:00:00+09:00',
  };
  reset({ myRequests: [urgentReading] });
  const c3 = currentCard(runner(Buddy)());
  assert.equal(hasCall(runner(c3.type, c3.props)()), 1, '급한 received 문의에 전화 카드가 중복되지 않아야 해요');
});

