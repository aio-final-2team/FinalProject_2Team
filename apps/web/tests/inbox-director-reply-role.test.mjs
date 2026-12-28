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
    export const useStaffReviews = () => ({ decide: {} });
    export const useMyConsultation = () => ({ data: null, isFetching: false, isError: false, isSuccess: true });
    export const useReviewList = () => ({ data: [], isFetching: false, isError: false, isSuccess: true });
  `,
  '@/api/requests': `export const useAiAnswered = () => ({ data: [], isFetching: false });`,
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
  '@/v2/live/OnState': `export const AiNote = ({ children }) => <section>{children}</section>; export const OnState = () => null; export const Who = () => null; export const LoadFail = () => null; export const Fail = ({ children }) => <p>{children}</p>;`,
  '@/v2/live/ThreadActions': `export const MoreMenu = () => null; export const ReasonSheet = () => null; export const dayText = () => ''; export const submitAction = () => {};`,
  '@/features/reviews/ReviewsPage': `export const reasonText = () => ''; export const original = () => null;`,
});

const detail = ({ assigneeId = 'director-1', assigneeRole = 'director', risk = 'normal' } = {}) => ({
  card: { id: 'card-1', kind: 'reply_draft', status: 'pending', version: 1, summary: '환불 요청',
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

test('담임이 원장 담당 글을 열면 원장 문구만 보이고 답장·일반·긴급 단추는 없어요', () => {
  const html = renderThread(detail({ risk: 'uncertain' }));
  assert.match(html, /원장님이 답하는 글이에요/);
  assert.doesNotMatch(html, /<textarea/);
  assert.doesNotMatch(html, />일반으로</);
  assert.doesNotMatch(html, />긴급으로</);
  assert.match(html, /답장은 원장님이 보내요\./);
});
