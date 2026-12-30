import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { CardDetail, ThreadV2 } = await fixture(`
  export { CardDetail } from '@/features/inbox/CardDetail';
  export { default as ThreadV2 } from '@/v2/live/ThreadV2';
`, {
  '@tanstack/react-query': `
    export const useQuery = ({ queryFn, enabled = true }) => {
      const value = enabled ? queryFn() : undefined;
      return { data: value && typeof value.then === 'function' ? value.then((v) => v) : value,
        isLoading: false, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    };
    export const useQueryClient = () => ({ invalidateQueries: () => Promise.resolve() });
    export const useMutation = () => ({ mutateAsync: () => Promise.resolve(), isPending: false });
    export const useQueries = () => [];
  `,
  '@/api/client': `
    export class ApiError extends Error {}
    export const api = () => ({ then: (resolve) => resolve(globalThis.__refundDetail) });
    export const uuid = () => 'fixture-key';
    export const getToken = () => ''; export const refreshSession = () => Promise.resolve();
  `,
  '@/api/stream': `export const useLiveStream = () => ({ data: null, isFetching: false });`,
  '@/app/session': `export const useSession = () => ({ user: globalThis.__refundUser });`,
  '@/api/reviews': `
    export const useCardsOf = () => ({ data: globalThis.__made });
    export const useFollowups = () => ({ byCard: new Map(globalThis.__mixed ?? []) });
    export const useStaffReviews = () => ({ decide: {} });
    export const useMyConsultation = () => ({ data: null, isFetching: false, isError: false, isSuccess: true });
    export const useReviewList = () => ({ data: [], isFetching: false, isError: false, isSuccess: true });
  `,
  '@/api/requests': `export const useRequest = (id) => ({ data: { request: { id, type: 'consultation', title: '상담도 받고 싶어요.', child_name: '하늘' } } }); export const useAiAnswered = () => ({ data: [], isFetching: false });`,
  '@/api/memory': `export const REASON_LABEL = {}; export const useRuleDecision = () => ({ mutate: () => {}, isPending: false });`,
  '@/components/Button': `export const Button = ({ children, onClick, disabled, ...props }) => <button onClick={onClick} disabled={disabled} {...props}>{children}</button>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/Sheet': `export const Sheet = () => null;`,
  '@/components/StateView': `export const SkeletonRows = () => null; export const StateView = () => null;`,
  '@/components/Tags': `export const Pill = () => null; export const StatusPill = () => null; export const TypeTag = () => null;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/AiNote': `export const CheckLine = () => null;`,
  '@/features/inbox/ConsultDelay': `export const ConsultDelay = () => null;`,
  '@/features/inbox/Reassign': `export const Reassign = () => <button>담당 바꾸기</button>;`,
  '@/features/inbox/InboxPage': `export const BackLink = () => null;`,
  '@/v2/live/Icons': `export const Back = () => null; export const Chev = () => null;`,
  '@/v2/live/media': `export const EvidenceChips = () => null;`,
  '@/v2/live/OnState': `export const OnSay = ({ say, children }) => <section className="onsay"><p>{say}</p>{children}</section>; export const OnCard = ({ title, agent, children }) => <div>{title}<span>{agent}</span>{children}</div>; export const Facts = ({ rows }) => <dl>{rows.flat().join(' ')}</dl>; export const OnState = () => null; export const Who = () => null; export const LoadFail = () => null; export const Fail = ({ children }) => <p>{children}</p>;`,
  '@/v2/live/ThreadActions': `export const MoreMenu = () => null; export const ReasonSheet = () => null; export const dayText = () => ''; export const submitAction = () => {};`,
  '@/v2/live/ReplyPhotos': `export default () => null;`,
  '@/v2/live/Preparation': `export const Preparation = () => null;`,
  '@/features/reviews/ReviewsPage': `export const holdMessages = () => []; export const reasonText = () => ''; export const original = () => null; export const eventConflictLines = () => [];`,
});

const detail = ({ assigneeId = 'director-1', assigneeRole = 'director', risk = 'normal' } = {}) => ({
  card: { id: 'card-1', kind: 'reply_draft', status: 'pending', is_closed: false, version: 1, summary: '환불 요청',
    draft: { text: '' }, assignee: { id: assigneeId, display_name: assigneeRole === 'director' ? '원장' : '담임', role: assigneeRole },
    check_result: null, check_attempts: 0, my_turn: false },
  request: { id: 'request-1', type: 'complaint', title: '환불 요청', body: '원비를 환불해 주세요.', status: 'awaiting_review',
    risk_level: risk, risk_category: null, repeat_count: null, parent_confirmed_at: null, classroom_id: 'class-1',
    created_at: '2026-12-25T09:00:00+09:00', updated_at: '2026-12-25T09:00:00+09:00', child_name: '하늘', requester_name: '보호자' },
  evidence: [], warnings: [], messages: [], parent_choices: [], director_instruction: null, timeline: [],
});

function renderCardDetail(payload, user) {
  globalThis.__refundDetail = payload;
  globalThis.__refundUser = user;
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(CardDetail,
    { id: 'card-1', role: 'director', backTo: '/inbox' })));
}

function renderThread(payload) {
  globalThis.__refundDetail = payload;
  globalThis.__refundUser = { id: 'teacher-1', role: 'teacher' };
  return renderToStaticMarkup(createElement(MemoryRouter, { initialEntries: ['/thread/card-1'] },
    createElement(Routes, null, createElement(Route, { path: '/thread/:cardId', element: createElement(ThreadV2) }))));
}

test('원장 본인 담당 회신에는 실제 답장 입력과 보내기가 보여요', () => {
  const html = renderCardDetail(detail(), { id: 'director-1', role: 'director' });
  assert.match(html, /<textarea/);
  assert.match(html, /승인하고 보내기/);
});

test('원장 화면에서 담임 담당 민원에는 답장 입력이 없어요', () => {
  const html = renderCardDetail(detail({ assigneeId: 'teacher-1', assigneeRole: 'teacher' }),
    { id: 'director-1', role: 'director' });
  assert.doesNotMatch(html, /<textarea/);
});

test('상담을 잡은 뒤 담임이 빠진 카드는 원장이 담당만 정할 수 있어요', () => {
  const booked = detail();
  Object.assign(booked.card, { kind: 'consult_slots', status: 'done', is_closed: true, assignee: null });
  Object.assign(booked.request, { type: 'consultation', status: 'sent_or_booked' });
  const html = renderCardDetail(booked, { id: 'director-1', role: 'director' });
  assert.match(html, /담당 바꾸기/);
  assert.doesNotMatch(html, /지시 남기기|확정하기|<textarea/);
  booked.card.assignee = { id: 'teacher-1', display_name: '담임', role: 'teacher' };
  assert.doesNotMatch(renderCardDetail(booked, { id: 'director-1', role: 'director' }), /담당 바꾸기/);
});

test('긴급 카드에 riskReason이 보인다', () => {
  const urgent = detail({ risk: 'urgent' });
  urgent.card.draft.risk_reason = '아이 안전을 바로 확인해야 해요';
  const html = renderCardDetail(urgent, { id: 'director-1', role: 'director' });
  assert.match(html, /아이 안전을 바로 확인해야 해요/);
});

test('담임이 원장 담당 글을 열면 원장 문구만 보이고 답장·일반·긴급 단추는 없어요', () => {
  const html = renderThread(detail({ risk: 'uncertain' }));
  assert.equal(html.match(/원장님이 직접 답하는 글이에요/g).length, 1); /* 같은 말을 두 곳에서 하지 않는다 */
  assert.doesNotMatch(html, /<textarea/);
  assert.doesNotMatch(html, />일반으로</);
  assert.doesNotMatch(html, />긴급으로</);
});

const reply = () => { const d = detail({ assigneeId: 'teacher-1', assigneeRole: 'teacher' }); d.card.my_turn = true; return d; };
const ask = { id: 'review-1', request_preview: '상담도 받고 싶어요.', target: { work_type: 'consultation', source_id: 'request-1' } };

test('섞인 상담 부탁은 답장 자리를 그대로 두고 그 글에서 이어 가요', () => {
  globalThis.__mixed = [['card-1', [ask]]];
  try {
    const html = renderThread(reply());
    assert.match(html, /<textarea/);
    assert.equal(html.match(/민원과 상담이 함께 왔어요/g).length, 1);
    assert.equal(html.match(/class="onsay"/g).length, 1); /* 온은 한 번만 말한다 */
    assert.match(html, /스케줄 에이전트/);
    assert.doesNotMatch(html, /시간을 찾/);
    assert.match(html, /상담도 받고 싶어요\./);
    assert.match(html, />상담으로 이어 가기</);
    /* 답장을 먼저 보낸 글에도 남아 있다 */
    const sent = reply(); sent.card.status = 'done'; sent.card.is_closed = true; sent.request.status = 'completed';
    const after = renderThread(sent);
    assert.match(after, />상담으로 이어 가기</);
    assert.match(after, /상담 부탁이 남아 있어요/);
    assert.doesNotMatch(after, /보호자에게 보낸 글이에요|처리가 끝난 글이에요/);
  } finally { globalThis.__mixed = undefined; }
});

test('상담 글에 상담 부탁이 하나 더 있으면 제목은 한 번만 적고 둘째를 이어 가요', () => {
  globalThis.__mixed = [['card-1', [ask]]];
  try {
    const payload = reply(); payload.request.type = 'consultation'; payload.card.kind = 'consult_slots';
    const html = renderThread(payload);
    assert.equal(html.match(/상담 부탁이 하나 더 있어요/g).length, 1);
    assert.match(html.match(/<h1>(.*?)<\/h1>/)[1].replace(/<[^>]+>/g, ''), /^[^·]*·?상담$/);
    assert.doesNotMatch(html, /상담과 상담/);
    assert.match(html, />상담으로 이어 가기</);
  } finally { globalThis.__mixed = undefined; }
});

test('이어 간 뒤에는 만든 상담 글로 가고, 글을 못 찾으면 상담 화면으로 가요', () => {
  const payload = reply();
  payload.timeline = [{ id: 1, action: 'assigned', actor_type: 'system', detail: { followup_request_id: 'request-2' }, created_at: '2026-12-28T09:00:00+09:00' }];
  globalThis.__made = new Map([['request-2', { id: 'card-2' }]]);
  try {
    const html = renderThread(payload);
    assert.match(html, /상담 요청을 만들었어요/);
    assert.match(html, /하늘 내용 상담도 받고 싶어요\./);
    assert.match(html, />상담 글 보기</);
    assert.match(html, /href="\/teacher\/inbox\/card-2"/);
    assert.doesNotMatch(html, /상담으로 이어 가기/);
  } finally { globalThis.__made = undefined; }
  assert.match(renderThread(payload), /href="\/teacher\/consults\/request-2"/);
});

test('보낸 글은 결과를 다시 말하지 않고 자료만 남겨요', () => {
  const sent = reply(); sent.card.status = 'done'; sent.card.is_closed = true; sent.request.status = 'completed'; sent.card.draft.text = '보낸 답장';
  sent.evidence = [{ source_kind: 'document', document_id: 'd', title: '가정통신문', location: '1쪽' }];
  const html = renderThread(sent);
  assert.doesNotMatch(html, /class="onsay"|보호자에게 보낸 글이에요/);
  assert.match(html, /원 자료 1개를 보고 쓴 초안이에요/);
  assert.equal(html.match(/처리가 끝난 글이에요/g).length, 1);
  const no = reply(); no.card.status = 'rejected'; no.card.is_closed = true;
  assert.match(renderThread(no), /진행하지 않기로 한 글이에요/);
});

test('말풍선에는 할 일과 까닭만 두고, 막힌 까닭과 AI 메모는 남겨요', () => {
  const bad = reply(); bad.card.draft.text = '초안'; bad.card.check_result = { passed: false, issues: [{ field: 'text', problem: '자료에 없는 시간이 적혀 있어요.' }] };
  const html = renderThread(bad);
  assert.match(html, /고쳐 쓴 답장만 보낼 수 있어요/);
  assert.match(html, /자료에 없는 시간이 적혀 있어요/);
  assert.doesNotMatch(html, /아래 입력창/);
  bad.card.check_result.issues = [];
  assert.match(renderThread(bad), /검사를 통과하지 못한 초안이에요/);
  const memo = reply(); memo.card.draft.teacher_note = '준비물은 도시락이에요.';
  assert.match(renderThread(memo), /확인 전이에요\. 보호자에게는 보이지 않아요/);
});

test('[TEST] 7-11 옛 문의·민원에 작성 실패가 오면 확인 문구와 직접 작성 칸을 보인다', () => {
  for (const type of ['inquiry', 'complaint']) {
    const data = reply();
    data.request.type = type;
    data.card.draft = {no_evidence:true};
    data.card.check_result = {passed:false, attempt:0, issues:[{field:'출처', problem:'[TEST] 초안 작성 실패'}]};
    const html = renderThread(data);
    assert.match(html, /초안 작성 실패/);
    assert.match(html, /<textarea/);
    assert.doesNotMatch(html, /모의 초안/);
  }
});

test('처리 과정은 실제로 한 일만 적어요', () => {
  const payload = reply(), at = '2026-12-28T09:00:00+09:00';
  payload.timeline = [
    { id: 1, action: 'classified', actor_type: 'agent', agent_name: 'supervisor', created_at: at },
    { id: 2, action: 'checked', actor_type: 'system', detail: { handoff_reason: 'ai_failed' }, created_at: at },
    { id: 3, action: 'checked', actor_type: 'system', detail: {}, created_at: at },
    { id: 4, action: 'checked', actor_type: 'agent', agent_name: 'checker', created_at: at },
  ];
  const html = renderThread(payload);
  assert.match(html, /유치온 AI가 종류를 나눔/);
  assert.match(html, /선생님 확인으로 넘김/);
  assert.equal(html.match(/초안의 날짜, 대상, 출처 검사/g).length, 1);
  assert.doesNotMatch(html, /체크 에이전트/);
});

test('[TEST] W-18 쓴 자료 수는 서버가 자료라고 한 것만 세요', () => {
  const data = reply();
  data.card.draft = { text: '화요일까지 내 주세요' };
  data.evidence = [
    { source_kind: 'document', document_id: 'd', title: '가정통신문', location: '원장님 지시' },
    { source_kind: 'director_instruction', title: '원장님 지시', location: '운영위 안내' },
  ];
  assert.match(renderThread(data), /원 자료 1개를 보고 쓴 초안이에요/);
  data.evidence = data.evidence.map(({ source_kind, ...e }) => e);
  assert.doesNotMatch(renderThread(data), /개를 보고 쓴|원 자료 없이/); // 종류를 모르면 세지 않아요
});
test('[TEST] U36 원장 상세에도 답을 쓴 사람의 이름과 역할을 보존해요',()=>{
  const payload=detail();payload.messages=[{id:1,sender_type:'user',sender_role:'parent',body:'[TEST] 문의',created_at:'2026-12-30T00:00:00Z'},
    {id:2,sender_type:'user',sender_role:'teacher',sender_label:'김담임',body:'[TEST] 답',created_at:'2026-12-30T00:01:00Z'}];
  const html=renderCardDetail(payload,{id:'director-1',role:'director'});
  assert.match(html,/김담임 · 선생님/);
});

test('[TEST] 예약 뒤 새 긴급 보고는 기존 예약을 두고 원장이 지시해요', () => {
  const data=detail({risk:'urgent'});
  data.card.kind='director_report'; data.card.after_booking=true;
  data.request.type='consultation'; data.request.status='sent_or_booked';
  assert.match(renderCardDetail(data,{id:'director-1',role:'director'}),/지시 남기기/);
  data.card.status='done'; data.card.is_closed=true;
  assert.doesNotMatch(renderCardDetail(data,{id:'director-1',role:'director'}),/지시 남기기/);
});
