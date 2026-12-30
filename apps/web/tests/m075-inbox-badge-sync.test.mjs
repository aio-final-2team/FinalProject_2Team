import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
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
      if (k.includes('needs_review') && k.includes('all')) return { data: globalThis.__v2Review };
      if (k.includes('uncertain')) return { data: globalThis.__judge };
      if (k.includes('note-batches')) return { data: { total: 0 } };
      return { data: undefined };
    };
    export const useQueryClient = () => ({ fetchQuery: () => Promise.resolve({ items: [], total: 0 }) });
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

test('[TEST] 8번: InboxV2 settle은 ["v2-inbox"]뿐 아니라 ["cards"] 캐시도 함께 무효화한다', () => {
  const src = readFileSync('src/v2/live/InboxV2.tsx', 'utf8');
  const settleBlock = src.slice(src.indexOf('const settle ='), src.indexOf('const normal ='));
  assert.match(settleBlock, /invalidateQueries\(\{\s*queryKey:\s*\["v2-inbox"\]\s*\}\)/);
  assert.match(settleBlock, /invalidateQueries\(\{\s*queryKey:\s*\["cards"\]\s*\}\)/);
});

test('[TEST] 8번: 담임 StaffLayout 배지는 InboxV2와 같은 v2-inbox needs_review 캐시를 읽어 목록 숫자와 맞춘다', () => {
  globalThis.__user = { id: 't-1', role: 'teacher', display_name: '담임', classroom_ids: ['cls-1'] };
  // 옛 useCards 캐시는 0건인데 v2-inbox 캐시에는 '일반으로'로 방금 옮겨진 1건이 반영돼 있다.
  globalThis.__cards = { counts: { review: 0 }, items: [] };
  globalThis.__v2Review = { total: 1, items: [{ id: 'c1', kind: 'reply_draft' }] };
  globalThis.__judge = { total: 0, items: [] };
  globalThis.__mixed = [];

  const html = renderToStaticMarkup(
    createElement(MemoryRouter, { initialEntries: ['/teacher/inbox'] }, createElement(StaffLayout, { role: 'teacher' })),
  );
  assert.equal(badgeOf(html, '받은함'), 1);
});
