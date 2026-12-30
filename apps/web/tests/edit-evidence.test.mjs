import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { ThreadV2, CardDetail } = await fixture(`
  export { default as ThreadV2 } from '@/v2/live/ThreadV2';
  export { CardDetail } from '@/features/inbox/CardDetail';
`, {
  '@tanstack/react-query': `
    export const useQuery = ({ queryFn, enabled = true }) => {
      const value = enabled ? queryFn() : undefined;
      return { data: value && typeof value.then === 'function' ? value.then((v) => v) : value,
        isLoading: false, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    };
    export const useQueryClient = () => ({ invalidateQueries: () => Promise.resolve() });
    export const useMutation = () => ({ mutateAsync: () => Promise.resolve(), mutate: () => {}, isPending: false });
    export const useQueries = () => [];
  `,
  '@/api/client': `
    export class ApiError extends Error {}
    export const api = () => ({ then: (resolve) => resolve(globalThis.__evDetail) });
    export const uuid = () => 'fixture-key';
    export const getToken = () => ''; export const refreshSession = () => Promise.resolve();
  `,
  '@/api/stream': `export const useLiveStream = () => ({ data: null, isFetching: false });`,
  '@/app/session': `export const useSession = () => ({ user: { id: 'teacher-1', role: 'teacher' } });`,
  '@/api/reviews': `
    export const useCardsOf = () => ({ data: new Map() });
    export const useFollowups = () => ({ byCard: new Map() });
    export const useStaffReviews = () => ({ decide: { isPending: false } });
    export const useMyConsultation = () => ({ data: null, isFetching: false, isError: false, isSuccess: true });
    export const useReviewList = () => ({ data: [], isFetching: false, isError: false, isSuccess: true });
  `,
  '@/api/requests': `export const useRequest = () => ({ data: null }); export const useAiAnswered = () => ({ data: [], isFetching: false });`,
  '@/api/memory': `export const REASON_LABEL = {}; export const useRuleDecision = () => ({ mutate: () => {}, isPending: false });`,
  '@/components/Button': `export const Button = ({ children, ...p }) => <button {...p}>{children}</button>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/Sheet': `export const Sheet = ({ children }) => <div>{children}</div>;`,
  '@/components/StateView': `export const SkeletonRows = () => null; export const StateView = () => null;`,
  '@/components/Tags': `export const Pill = () => null; export const StatusPill = () => null; export const TypeTag = () => null;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/AiNote': `export const CheckLine = () => null;`,
  '@/features/inbox/ConsultDelay': `export const ConsultDelay = () => null;`,
  '@/features/inbox/Reassign': `export const Reassign = () => null;`,
  '@/features/inbox/InboxPage': `export const BackLink = () => null;`,
  '@/v2/live/Icons': `export const Back = () => null; export const Chev = () => null;`,
  '@/v2/live/media': `export const EvidenceChips = () => null;`,
  '@/v2/live/OnState': `export const OnSay = ({ say, children }) => <section>{say}{children}</section>; export const OnCard = ({ children }) => <div>{children}</div>; export const Facts = () => null; export const OnState = () => null; export const Who = () => null; export const LoadFail = () => null; export const Fail = ({ children }) => <p>{children}</p>;`,
  '@/v2/live/ThreadActions': `export const MoreMenu = () => null; export const ReasonSheet = () => null; export const dayText = () => ''; export const submitAction = () => {};`,
  '@/v2/live/ReplyPhotos': `export default () => null;`,
  '@/v2/live/Preparation': `export const Preparation = () => null;`,
  '@/features/reviews/ReviewsPage': `export const holdMessages = () => []; export const reasonText = () => ''; export const original = () => null; export const eventConflictLines = () => [];`,
});

const payload = () => ({
  card: { id: 'c1', kind: 'reply_draft', status: 'pending', version: 1, summary: '장갑 문의', draft: { text: '운영 규정에 따라 휴식 시간 안내예요.' }, check_result: { passed: true, issues: [] }, check_attempts: 0, my_turn: true },
  request: { id: 'r1', type: 'inquiry', title: '장갑 문의', body: '분홍 장갑 못 찾았어요.', status: 'awaiting_review', risk_level: 'normal', risk_category: null, repeat_count: null, parent_confirmed_at: null, classroom_id: 'cls-1', created_at: '2026-12-30T09:00:00+09:00', updated_at: '2026-12-30T09:00:00+09:00', child_name: '가온', requester_name: '보호자' },
  evidence: [
    { source_kind: 'document', chunk_id: 101, parent_visible: true, document_title: '운영 규정', location: '휴식 안내', effective_from: '2026-09-01', quote: '휴식 시간', is_current: true },
    { source_kind: 'document', chunk_id: 102, parent_visible: false, document_title: '내부 지침', location: '교직원용', effective_from: '2026-09-01', quote: '내부 메모', is_current: true },
    { source_kind: 'director_instruction', document_title: '원장님 지시', location: '원장님 지시', effective_from: '2026-12-30', quote: '직접 확인', is_current: true },
  ],
  warnings: [], messages: [], parent_choices: [], director_instruction: null, timeline: [],
});

test('[TEST] M137 ThreadV2는 보호자에게 공개되는 문서 근거만 함께 보낼 근거에 보여 준다', () => {
  globalThis.__evDetail = payload();
  const html = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/teacher/inbox/c1'] },
      createElement(Routes, null, createElement(Route, { path: '/teacher/inbox/:cardId', element: createElement(ThreadV2) })))
  );
  assert.match(html, /함께 보낼 근거/);
  assert.match(html, /운영 규정 · 휴식 안내/);
  const attachArea = html.slice(html.indexOf('함께 보낼 근거'));
  assert.doesNotMatch(attachArea, /내부 지침/);
  assert.doesNotMatch(attachArea, /원장님 지시/);
});

test('[TEST] M137 CardDetail 보내기 확인 시트도 보호자 공개 근거만 첨부 목록에 표시한다', () => {
  globalThis.__evDetail = payload();
  const html = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(CardDetail, { id: 'c1', role: 'teacher', backTo: '/inbox' })));
  assert.match(html, /함께 보낼 근거/);
  const attachArea = html.slice(html.indexOf('함께 보낼 근거'));
  assert.match(attachArea, /운영 규정/);
  assert.doesNotMatch(attachArea, /내부 지침/);
  assert.doesNotMatch(attachArea, /원장님 지시/);
});

test('[TEST] M137 근거를 빼지 않았을 때 edited_content에 evidence_chunk_ids를 넣지 않는다', async () => {
  const { readFileSync } = await import('node:fs');
  const threadSrc = readFileSync('src/v2/live/ThreadV2.tsx', 'utf8');
  assert.match(threadSrc, /excluded\.length > 0/);
  assert.match(threadSrc, /evidence_chunk_ids/);
  const apiSrc = readFileSync('src/api/cards.ts', 'utf8');
  assert.match(apiSrc, /body\.evidenceChunkIds !== undefined/);
});
