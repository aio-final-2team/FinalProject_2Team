import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 학부모는 '전체 > 원 > 가정통신문·식단표'에서 목록을 열고 원문으로 가요(12/28). */
const { list, notice, all } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter, Route, Routes } from 'react-router';
  import DocsV2 from '@/v2/parent/DocsV2';
  import { AllV2, NoticeV2 } from '@/v2/parent/MoreV2';
  const draw = (at, path, element) => renderToStaticMarkup(<MemoryRouter initialEntries={[at]}><Routes><Route path={path} element={element} /></Routes></MemoryRouter>);
  export const list = (docs) => { globalThis.docs = docs; return draw('/parent/all/docs', '/parent/all/docs', <DocsV2 />); };
  export const notice = (at) => draw(at, '/parent/notice/:id', <NoticeV2 />);
  export const all = () => draw('/parent/all', '/parent/all', <AllV2 />);
`, {
  '@/api/documents': `export const DOC_TYPE_LABEL = { notice: '가정통신문', menu: '식단표' };
    export const useDocuments = () => globalThis.docs;
    export const useDocument = () => ({ data: { title: '[TEST] 1월 식단표', chunks: [] } });`,
  '@/app/session': 'export const useSession = () => ({});',
  '@/app/theme': 'export const useTheme = () => ({}); export const setTheme = () => {};',
  '@/app/usePushOpen': 'export const usePushOpen = () => {};',
  '@/api/notifications': 'export const distinctNotifications = items => items; export const useNotifications = () => ({}); export const useReadNotification = () => ({});',
  '@/api/staff': `export const kstDate = () => '2026-12-28'; export const kstDay = kstDate; export const useCalendar = () => ({ data: [] });`,
  '@/config/features': 'export const SHOW_OPTIONAL_FEATURES = false;',
  '@/components/Brand': 'export const Buddy = () => null;',
  '@/components/Markdown': 'export const Markdown = () => null;',
  '@/v2/parent/ParentV2Layout': `export const Ic = {}; export const Av = () => null;
    export const BackTop = ({ to, label, title }) => <header><a href={to}>{label}</a><h1>{title}</h1></header>;`,
  '@/v2/parent/Todo': 'export const SchedRow = () => null; export const mergeEvents = (x) => x;',
  '@/v2/parent/data': `export const md = (d) => d.slice(5).split('-').map(Number).join('월 ') + '일'; export const hm = md; export const findNote = md;
    export const useChild = () => ({ child: undefined, kids: [] }); export const useTodayBooking = () => undefined; export const useTodayRequests = () => ({});`,
});
const doc = (id, doc_type, title, effective_from) => ({ id, doc_type, title, effective_from });

test('목록은 시작일이 최근인 것부터 종류·제목·날짜를 보여 주고, 누르면 원문으로 가요', () => {
  const html = list({ data: [doc('n1', 'notice', '[TEST] 겨울방학 안내', '2026-12-14'), doc('m1', 'menu', '[TEST] 1월 식단표', '2027-01-04')] });
  assert.match(html, /href="\/parent\/notice\/m1\?from=docs".*\[TEST\] 1월 식단표.*식단표 · 1월 4일부터.*href="\/parent\/notice\/n1\?from=docs".*\[TEST\] 겨울방학 안내.*가정통신문 · 12월 14일부터/);
});

test('올라온 자료가 없으면 없다고, 못 불러오면 다시 불러오기를 보여 줘요', () => {
  assert.match(list({ data: [] }), /아직 올라온 가정통신문·식단표가 없어요/);
  assert.match(list({ isError: true }), /불러오지 못했어요.*다시 불러오기/);
});

test('원문의 뒤로는 목록에서 왔을 때만 목록으로, 그 밖에는 원 일정으로 가요', () => {
  assert.match(notice('/parent/notice/m1?from=docs'), /<a href="\/parent\/all\/docs">목록</);
  assert.match(notice('/parent/notice/m1'), /<a href="\/parent\/schedule">원 일정</);
});

test("'전체 > 원'의 원 소식 다음에 줄이 있고 그 주소가 열려요", () => {
  assert.match(all(), /원 소식.*href="\/parent\/all\/docs".*가정통신문·식단표/);
  assert.match(readFileSync('src/app/router.tsx', 'utf8'), /path: "all\/docs", element: <DocsP2 \/>/);
});
