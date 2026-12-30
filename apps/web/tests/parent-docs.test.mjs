import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 학부모는 '전체 > 원 > 가정통신문'에서 목록을 열고 원문으로 가요(12/28). */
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
    export const useDocument = () => ({ data: { title: '식단표 · 1/4', display_title: '[TEST] 1월 식단표', doc_type: 'menu', effective_from: '2027-01-04', chunks: [], ...globalThis.opened } });`,
  '@/api/orgPhone': 'export const useOrgPhone = () => ({ data: globalThis.orgPhone });',
  '@/app/session': 'export const useSession = () => ({});',
  '@/app/theme': 'export const useTheme = () => ({}); export const setTheme = () => {};',
  '@/app/usePushOpen': 'export const usePushOpen = () => {};',
  '@/api/notifications': 'export const distinctNotifications = items => items; export const useNotifications = () => ({}); export const useReadNotification = () => ({});',
  '@/api/staff': `export const kstDate = () => '2026-12-28'; export const kstDay = kstDate; export const calendarQuery = () => ({}); export const useCalendar = () => ({ data: [] });`,
  '@/config/features': 'export const SHOW_OPTIONAL_FEATURES = false;',
  '@/components/Brand': 'export const Buddy = () => null;',
  '@/components/Markdown': 'export const Markdown = ({ text }) => <p>{text}</p>;',
  '@/v2/parent/ParentV2Layout': `export const Ic = {}; export const Av = () => null;
    export const BackTop = ({ to, label, title, sub }) => <header><a href={to}>{label}</a><h1>{title}</h1><p>{sub}</p></header>;`,
  '@/v2/parent/WeekMeals': 'export const WeekMeals = () => null;',
  '@/v2/parent/Todo': 'export const SchedRow = () => null; export const Checking = () => null;',
  '@/v2/parent/data': `export const md = (d) => d.slice(5).split('-').map(Number).join('월 ') + '일'; export const hm = md; export const findNote = md;
    export const useChild = () => ({ child: undefined, kids: [] }); export const useTodayBooking = () => undefined; export const useTodayRequests = () => ({});`,
});
const doc = (id, doc_type, display_title, effective_from, title = '가정통신문 · 12/28') => ({ id, doc_type, title, display_title, effective_from });

test('목록은 시작일이 최근인 것부터 종류·제목·날짜를 보여 주고, 누르면 원문으로 가요', () => {
  const html = list({ data: [doc('n1', 'notice', '[TEST] 겨울방학 안내', '2026-12-14'), doc('n2', 'notice', '[TEST] 새해 안내', '2027-01-04'), doc('m1', 'menu', '[TEST] 1월 식단표', '2027-01-04')] });
  assert.doesNotMatch(html, /식단표/); /* 식단표 파일은 식단표 화면에 */
  assert.match(html, /href="\/parent\/notice\/n2\?from=docs".*\[TEST\] 새해 안내.*가정통신문 · 1\/4.*href="\/parent\/notice\/n1\?from=docs".*\[TEST\] 겨울방학 안내.*가정통신문 · 12\/14/);
});

test('같은 날 통신문 두 건은 제목으로 갈리고, 제목이 없는 예전 자료는 종류·날짜를 한 번만 보여 줘요', () => {
  const html = list({ data: [doc('a', 'notice', '[TEST] 재롱잔치 안내', '2026-12-28'), doc('b', 'notice', '[TEST] 겨울방학 안내', '2026-12-28')] });
  assert.match(html, /재롱잔치 안내<\/p><p class="d">가정통신문 · 12\/28<.*겨울방학 안내<\/p><p class="d">가정통신문 · 12\/28</);
  assert.equal(list({ data: [doc('old', 'notice', null, '2026-12-28')] }).split('가정통신문 · 12/28').length, 2);
});

test('원문도 목록과 같은 제목 아래에 종류·날짜를 보여 줘요', () => {
  assert.match(notice('/parent/notice/m1'), /<h1>\[TEST\] 1월 식단표<\/h1><p>식단표 · 1\/4<\/p>/);
});

test('올라온 자료가 없으면 없다고, 못 불러오면 다시 불러오기를 보여 줘요', () => {
  assert.match(list({ data: [] }), /아직 올라온 가정통신문이 없어요/);
  assert.match(list({ isError: true }), /불러오지 못했어요.*다시 불러오기/);
});

test('원문의 뒤로는 목록에서 왔을 때만 목록으로, 그 밖에는 원 일정으로 가요', () => {
  assert.match(notice('/parent/notice/m1?from=docs'), /<a href="\/parent\/all\/docs">가정통신문</);
  assert.match(notice('/parent/notice/m1?from=meals'), /<a href="\/parent\/all\/meals">식단표</);
  assert.match(notice('/parent/notice/m1'), /<a href="\/parent\/schedule">원 일정</);
});

test("'전체 > 원'에 선생님처럼 식단표·가정통신문·원 일정이 따로 있고 그 주소가 열려요", () => {
  assert.match(all(), /href="\/parent\/all\/meals".*식단표.*href="\/parent\/all\/docs".*가정통신문.*href="\/parent\/schedule".*원 일정/);
  assert.doesNotMatch(all(), /원 소식/); /* 원 소식은 피드 탭에서만 */
  assert.match(readFileSync('src/app/router.tsx', 'utf8'), /path: "all\/docs", element: <DocsP2 \/>/);
});

test('원에서 확인 중인 줄에는 그 값 옆에 표시하고, 다른 줄은 그대로 보여 줘요', () => {
  globalThis.opened = { chunks: [{ index: 0, content: '재롱잔치 안내\n12월 17일에 해요\n12월 21일에 쉬어요' }], checking: [{ index: 0, line: 2, value: '12월 17일' }] };
  assert.match(notice('/parent/notice/m1'), /확인하고 있는 내용이 있어요.*12월 17일\(확인 중\)에 해요\n12월 21일에 쉬어요/s);
  globalThis.opened.checking[0].changed = true; // 원에서 다른 자료가 맞다고 정한 뒤
  const changed = notice('/parent/notice/m1');
  assert.match(changed, /12월 17일\(바뀌었어요\)에 해요\n12월 21일에 쉬어요/);
  assert.doesNotMatch(changed, /확인 중|확인하고 있는/);
  globalThis.opened = undefined;
});

test('원문 제목은 머리글에 한 번만 나오고, 확인 중 표시는 제 줄에 남아요', () => {
  const chunk = { index: 0, location: null, suspicious: false, content: '## [TEST] 1월 식단표\n1월 4일 개학\n1월 8일 소풍' };
  globalThis.opened = { chunks: [chunk], checking: [{ index: 0, line: 3, value: '1월 8일', changed: false }] };
  const html = notice('/parent/notice/m1');
  delete globalThis.opened;
  assert.equal(html.split('[TEST] 1월 식단표').length, 2);
  assert.match(html, /1월 4일 개학\n[^\n]*1월 8일[^\n]*확인 중/);
  assert.doesNotMatch(html, /1월 4일[^\n]*확인 중/);
});

test('목록은 이번 주·다음 주·이전 순이고, 한 자료는 한 번만, 이전은 다섯 건만 먼저 보여요', () => {
  const old = ['2026-11-01', '2026-11-02', '2026-11-03', '2026-11-04'].map((d, i) => doc(`o${i}`, 'notice', `[TEST] 지난 안내 ${i}`, d));
  const html = list({ data: [...old, doc('m', 'notice', '[TEST] 월간 일정', '2026-12-01'), doc('p', 'notice', '[TEST] 지난주 안내', '2026-12-27'), doc('t', 'notice', '[TEST] 이번 주 안내', '2026-12-28'), doc('s', 'notice', '[TEST] 일요일 안내', '2027-01-03'), doc('n', 'notice', '[TEST] 새해 안내', '2027-01-04'), doc('f', 'notice', '[TEST] 2월 안내', '2027-01-11')] });
  assert.match(html, /이번 주 \(.*일요일 안내.*이번 주 안내.*다음 주 이후.*2월 안내.*새해 안내.*이전.*지난주 안내.*월간 일정.*지난 안내 3.*지난 안내 1.*1개 더 보기/);
  for (const id of ['p', 'm', 't', 's', 'n', 'f', 'o3']) assert.equal(html.split(`notice/${id}?`).length, 2, id);
  assert.match(list({ data: [doc('n', 'notice', '[TEST] 새해 안내', '2027-01-04')] }), /다음 주 \(/);
  assert.doesNotMatch(html, /지난 안내 0/);
});

test('원 전화번호는 원장님이 적은 번호로만 걸리고, 없으면 가정통신문을 보라고 해요', () => {
  globalThis.orgPhone = undefined; // 아직 모를 때는 없다고 말하지 않아요
  assert.doesNotMatch(all() + notice('/parent/notice/m1'), /원에 전화하기/);
  globalThis.orgPhone = '02-1234-5678';
  assert.match(all(), /href="tel:0212345678".*원에 전화하기.*02-1234-5678/);
  assert.match(notice('/parent/notice/m1'), /href="tel:0212345678"/);
  globalThis.orgPhone = null;
  assert.match(all(), /href="\/parent\/all\/docs"[^>]*>(?:(?!<\/a>).)*원에 전화하기(?:(?!<\/a>).)*가정통신문에 적힌 번호를 봐 주세요/);
});
