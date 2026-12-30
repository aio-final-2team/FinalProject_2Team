import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { MemoryRouter } from 'react-router';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { StaffLayout } = await fixture(`
  export { StaffLayout } from '@/layouts/StaffLayout';
`, {
  '@tanstack/react-query': `
    export const useQuery = ({ enabled = true, queryKey }) => {
      if (!enabled) return { data: undefined };
      const k = JSON.stringify(queryKey);
      if (k.includes('uncertain')) return { data: globalThis.__judge };
      if (k.includes('note-batches')) return { data: { total: 0 } };
      return { data: undefined };
    };
  `,
  '@/api/client': `export const api = () => Promise.resolve({});`,
  '@/api/care': `export const useCareRequests = () => ({ data: [], isLoading: false }); export const careToCheck = () => false;`,
  '@/api/cards': `
    export const useCards = () => ({ data: globalThis.__cards });
    export const inboxReviewCount = ({ role, reviewTotal, reviewItems = [], uncertainTotal, uncertainItems = [], excludedReports, mixedCount = 0 }) => {
      if (role === 'director') return reviewTotal;
      const dailyNotes = reviewItems.filter((c) => c.kind === 'daily_note').length;
      const judgeCount = (uncertainTotal ?? uncertainItems.length) - (excludedReports ?? uncertainItems.filter((c) => c.kind === 'director_report').length);
      return Math.max(0, reviewTotal - dailyNotes) + Math.max(0, judgeCount) + mixedCount;
    };
  `,
  '@/api/notes': `export const useNotes = () => ({ data: [] });`,
  '@/api/reviews': `
    export const useFollowups = () => ({ left: globalThis.__mixed ?? [], cardOf: () => undefined });
    export const useReviewList = () => ({ data: [] });
  `,
  '@/app/session': `export const useSession = () => ({ user: globalThis.__user, signOut: () => {} });`,
  '@/components/MeSheet': `export const MeSheet = () => null;`,
  '@/components/TabBar': `
    export const tabOn = () => false;
    export const TabBar = ({ items }) => <div data-tabbar>{items.map((it) => <span key={it.to} data-tab={it.label}>{it.count}</span>)}</div>;
  `,
  '@/components/OfflineBar': `export const OfflineBar = () => null;`,
  '@/components/Brand': `export const MainLogo = () => null; export const SymbolMark = () => null;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/v2/live/keepScroll': `export const navKind = () => 'tab';`,
});

const badgeOf = (html, label) => {
  const m = html.match(new RegExp(`data-tab="${label}">(\\d+)<`));
  return m ? Number(m[1]) : null;
};

test('[TEST] M075 원장 받은함 배지 숫자는 daily_note가 있어도 확인 필요 목록 수(19)와 같다', () => {
  globalThis.__user = { id: 'dir-1', role: 'director', display_name: '원장', classroom_ids: [] };
  globalThis.__cards = {
    counts: { review: 19 },
    items: [{ id: 'n1', kind: 'daily_note' }, { id: 'c1', kind: 'reply_draft' }],
  };
  globalThis.__judge = undefined;
  globalThis.__mixed = [];

  const html = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/director/overview'] }, createElement(StaffLayout, { role: 'director' })),
  );
  assert.equal(badgeOf(html, '받은함'), 19);
});

test('[TEST] M075 담임 받은함 배지 숫자는 daily_note를 빼고 판단 필요·섞인 부탁을 더한다', () => {
  globalThis.__user = { id: 't-1', role: 'teacher', display_name: '담임', classroom_ids: ['cls-1'] };
  globalThis.__cards = {
    counts: { review: 10 },
    items: [{ id: 'n1', kind: 'daily_note' }, { id: 'c1', kind: 'reply_draft' }],
  };
  globalThis.__judge = {
    total: 3,
    items: [{ kind: 'reply_draft' }, { kind: 'director_report' }, { kind: 'reply_draft' }],
  };
  globalThis.__mixed = [{ id: 'm1' }];

  const html = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/teacher/home'] }, createElement(StaffLayout, { role: 'teacher' })),
  );
  // 10 - 1(daily_note) + (3 - 1(director_report)) + 1(mixed) = 12
  assert.equal(badgeOf(html, '받은함'), 12);
});

const { inboxReviewCount } = await fixture(`export { inboxReviewCount } from '@/api/cards';`, {
  '@/api/stream': `export const useLiveStream = () => ({});`,
  '@tanstack/react-query': `export const useMutation = () => ({}); export const useQueries = () => []; export const useQuery = () => ({}); export const useQueryClient = () => ({});`,
  '@/app/session': `export const useSession = () => ({ user: null });`,
  '@/api/client': `export const api = () => Promise.resolve({}); export const uuid = () => 'k';`,
});

test('[TEST] M075 inboxReviewCount 단일 함수 단위 검증', () => {
  assert.equal(
    inboxReviewCount({ role: 'director', reviewTotal: 19, reviewItems: [{ kind: 'daily_note' }], uncertainTotal: 5, mixedCount: 2 }),
    19,
  );
  assert.equal(
    inboxReviewCount({
      role: 'teacher',
      reviewTotal: 1,
      reviewItems: [{ kind: 'daily_note' }, { kind: 'daily_note' }],
      uncertainTotal: 1,
      uncertainItems: [{ kind: 'director_report' }, { kind: 'director_report' }],
    }),
    0,
  );
  assert.equal(
    inboxReviewCount({
      role: 'teacher',
      reviewTotal: 5,
      reviewItems: [{ kind: 'daily_note' }, { kind: 'reply_draft' }],
      uncertainTotal: 3,
      uncertainItems: [{ kind: 'director_report' }, { kind: 'reply_draft' }],
      excludedReports: 1,
      mixedCount: 2,
    }),
    8,
  );
});
