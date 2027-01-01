import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router';
import { fixture } from './render.mjs';

const { StaffLayout, InboxV2, InboxPage } = await fixture(`
  export { StaffLayout } from '@/layouts/StaffLayout';
  export { default as InboxV2 } from '@/v2/live/InboxV2';
  export { InboxPage } from '@/features/inbox/InboxPage';
`, {
  '@tanstack/react-query': `
    export const useQuery = ({ queryKey, queryFn, enabled = true }) => {
      if (!enabled) return { data: undefined, isPending: false, isLoading: false, isLoadingError: false, isError: false, refetch: () => {} };
      if (queryKey[0] === 'v2-inbox' && queryKey[1] === 'note-batches') {
        return { data: { total: 0 }, isPending: false, isLoading: false, isLoadingError: false, isError: false, refetch: () => {} };
      }
      if (queryKey[0] === 'v2-inbox') {
        globalThis.__badgeCalls.push({ queryKey, result: globalThis.__teacherQueue });
        return { data: globalThis.__teacherQueue, isPending: false, isLoading: false, isLoadingError: false, isError: false, refetch: () => {} };
      }
      void queryFn;
      return { data: undefined, isPending: false, isLoading: false, isLoadingError: false, isError: false, refetch: () => {} };
    };
    export const useQueries = ({ queries }) => queries.map(() => ({ data: undefined }));
    export const useMutation = () => ({ mutate: () => {}, mutateAsync: () => Promise.resolve(), isPending: false });
    export const useQueryClient = () => ({
      invalidateQueries: () => Promise.resolve(),
      prefetchQuery: () => Promise.resolve(),
      fetchQuery: () => Promise.resolve(globalThis.__teacherQueue),
    });
  `,
  '@/app/session': `
    export const useSession = () => ({
      user: globalThis.__badgeUser,
      signOut: () => {},
    });
  `,
  '@/api/client': `
    export class ApiError extends Error {}
    export const api = () => Promise.resolve({});
    export const fetchBlobUrl = () => Promise.resolve('');
  `,
  '@/api/cards': `
    export const useInboxSummary = () => ({ data: globalThis.__badgeSummary });
    export const readInbox = (queue, page, size) => {
      globalThis.__badgeCalls.push({ queue, page, size });
      return Promise.resolve(globalThis.__teacherQueue);
    };
    export const useCards = (filter, type, queue) => {
      globalThis.__directorCalls.push({ filter, type, queue });
      return {
        data: globalThis.__directorCards,
        isLoading: false,
        isError: false,
        refetch: () => {},
        dataUpdatedAt: Date.now(),
      };
    };
  `,
  '@/api/care': `
    export const careToCheck = () => false;
    export const useCareRequests = () => ({ data: [], isLoading: false });
  `,
  '@/api/notes': `
    export const useNotes = () => ({ data: [] });
  `,
  '@/api/reviews': `
    export const useFollowups = () => ({ byCard: new Map(), left: [], loading: false, cardOf: () => undefined });
    export const useReviewList = () => ({ data: [] });
  `,
  '@/api/requests': `
    export const TYPE_LABEL = { inquiry: '문의', complaint: '민원', consultation: '상담' };
    export const useAiAnswered = () => ({ data: [] });
  `,
  '@/components/Brand': `
    export const MainLogo = () => null;
    export const SymbolMark = () => null;
  `,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/MeSheet': `export const MeSheet = () => null;`,
  '@/components/OfflineBar': `export const OfflineBar = () => null;`,
  '@/components/TabBar': `export const TabBar = () => null; export const tabOn = () => false;`,
  '@/components/ScreenTop': `export const ScreenTop = ({ title }) => <h1>{title}</h1>;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => children;`,
  '@/components/StateView': `export const EmptyState = () => null; export const SkeletonRows = () => null; export const StateView = () => null;`,
  '@/components/Tags': `export const Pill = () => null; export const StatusPill = () => null; export const TypeTag = () => null; export const WeightIcon = () => null;`,
  '@/features/inbox/CardDetail': `export const CardDetail = () => null;`,
  '@/v2/live/keepScroll': `export const navKind = () => 'tab';`,
  '@/v2/live/Icons': `export const Chev = () => null;`,
  '@/v2/live/ListRow': `export const ListRow = ({ title }) => <a data-list-row>{title}</a>;`,
  '@/v2/live/useFold': `export const FoldList = ({ items, children }) => <div>{items.map((item, idx) => <div key={item.id ?? idx}>{children(item)}</div>)}</div>;`,
  '@/v2/live/OnState': `
    export const OnState = ({ title }) => <p>{title}</p>;
    export const LoadFail = ({ title }) => <p>{title}</p>;
    export const Fail = ({ children }) => <p>{children}</p>;
  `,
  '@/v2/live/ThreadActions': `
    export const ReasonSheet = () => null;
    export const dayText = () => '';
    export const submitAction = () => Promise.resolve();
  `,
  '@/v2/live/cardState': `
    export const allNames = (base) => [base];
    export const inboxReply = () => false;
    export const mixedNames = () => ['문의'];
    export const replyCard = () => false;
  `,
});

const item = (id, more = {}) => ({
  id,
  kind: 'reply_draft',
  version: 1,
  status: 'pending',
  status_label: '확인 필요',
  request_id: `req-${id}`,
  request_type: 'inquiry',
  title: `[TEST] 글 ${id}`,
  child_id: `child-${id}`,
  child_name: '[TEST] 아이',
  is_urgent: false,
  inbox_filter: 'needs_review',
  teacher_tab: 'needs_review',
  home_tab: 'send',
  is_closed: false,
  ...more,
});

test('[TEST] 담임 받은함 메뉴 숫자는 서버 summary.teacher_now와 같고, 열리는 목록의 탭 숫자·항목 수와 일치해요', () => {
  const teacherItems = [
    item('t1'),
    item('t2', { kind: 'consult_slots', request_type: 'consultation' }),
    item('t3', { inbox_filter: 'uncertain', home_tab: 'ask' }),
  ];
  globalThis.__badgeCalls = [];
  globalThis.__badgeUser = { id: 'teacher-1', role: 'teacher', display_name: '[TEST] 담임', classroom_ids: ['cls-1'] };
  globalThis.__badgeSummary = { teacher_now: 3, teacher_waiting: 1, waiting: 5 };
  globalThis.__teacherQueue = { items: teacherItems, total: 3, summary: globalThis.__badgeSummary };

  const layoutHtml = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/teacher/home'] },
      createElement(StaffLayout, { role: 'teacher' })),
  );
  assert.match(layoutHtml, /href="\/teacher\/inbox"[^>]*>[\s\S]*?받은함[\s\S]*?<span[^>]*>3<\/span>/);

  const inboxHtml = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/teacher/inbox'] },
      createElement(Routes, null,
        createElement(Route, { path: '/teacher/inbox', element: createElement(InboxV2) }))),
  );
  assert.match(inboxHtml, /선생님 차례<b class="num">3<\/b>/);
  assert.match(inboxHtml, /먼저 정할 글 1/);
  assert.equal((inboxHtml.match(/data-list-row/g) ?? []).length, 2);
  assert.equal((inboxHtml.match(/class="judge"/g) ?? []).length, 1);
  assert.equal(globalThis.__teacherQueue.total, globalThis.__badgeSummary.teacher_now);
});

test('[TEST] 원장 받은함 메뉴 숫자는 서버 summary.waiting과 같고, 열리는 queue=waiting 목록 건수·항목 수와 일치해요', () => {
  const directorItems = [
    item('d1', { id: 'd1', type: 'inquiry', risk: 'normal', createdAt: '2026-12-31T09:00:00+09:00', sources: [], history: [], escalated: false, assigned: true }),
    item('d2', { id: 'd2', type: 'complaint', risk: 'normal', createdAt: '2026-12-31T09:05:00+09:00', sources: [], history: [], escalated: false, assigned: true }),
    item('d3', { id: 'd3', type: 'consultation', risk: 'normal', createdAt: '2026-12-31T09:10:00+09:00', sources: [], history: [], escalated: false, assigned: true }),
    item('d4', { id: 'd4', type: 'inquiry', risk: 'normal', createdAt: '2026-12-31T09:15:00+09:00', sources: [], history: [], escalated: false, assigned: true }),
  ];
  globalThis.__directorCalls = [];
  globalThis.__badgeUser = { id: 'director-1', role: 'director', display_name: '[TEST] 원장', classroom_ids: [] };
  globalThis.__badgeSummary = { waiting: 4, reports: 1, teacher_now: 0 };
  globalThis.__directorCards = {
    summary: globalThis.__badgeSummary,
    items: directorItems,
    counts: { review: 2, judge: 1, unassigned: 0, hold: 1, progress: 0, done: 0 },
    typeCounts: { all: 4, complaint: 1, consultation: 1, inquiry: 2, rule: 0 },
  };

  const layoutHtml = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/director/overview'] },
      createElement(StaffLayout, { role: 'director' })),
  );
  assert.match(layoutHtml, /href="\/director\/inbox\?queue=waiting"[^>]*>[\s\S]*?받은함[\s\S]*?<span[^>]*>4<\/span>/);

  const inboxHtml = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/director/inbox?queue=waiting'] },
      createElement(Routes, null,
        createElement(Route, { path: '/director/inbox', element: createElement(InboxPage, { role: 'director' }) }))),
  );
  assert.match(inboxHtml, /전체 대기 · 4건/);
  assert.equal(globalThis.__directorCalls[0].queue, 'waiting');
  assert.equal(globalThis.__directorCards.items.length, globalThis.__badgeSummary.waiting);
});
