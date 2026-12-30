import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 식단 API는 쉬는 날을 빼고 준다. 그래도 월~금 다섯 칸이 보이고 쉬는 날은 이름이 붙는다(12/29) */
const { draw, closedName } = await fixture(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import WeekMeals from '@/v2/parent/WeekMeals';
  export { closedName } from '@/domain/closedDay';
  export const draw = (s) => { Object.assign(globalThis, s); return renderToStaticMarkup(<WeekMeals />); };
`, {
  '@tanstack/react-query': 'export const useQuery = () => ({ data: globalThis.cal });',
  'react-router': 'export const Link = ({ to, children }) => <a href={to}>{children}</a>; export const useSearchParams = () => [new URLSearchParams(), () => {}];',
  '@/api/documents': `export const DOC_TYPE_LABEL = { menu: '식단표' }; export const useDocuments = () => ({ data: globalThis.docs ?? [] });`,
  '@/api/staff': `export const kstDate = () => '2026-12-25'; export const calendarQuery = () => ({});`,
  '@/api/meals': `export const allergyLine = a => a.answer === 'yes' ? a.item + ' 들어가요 · ' + a.foods.join(', ') : a.item + ' 아직 확인 안 됐어요 · ' + a.foods.join(', '); export const NO_MARK = '알레르기 표시 없음'; export const noMark = m => m.dishes.length > 0 && !m.dishes.some(d => d.numbers.length > 0); export const addDays = (d, n) => new Date(Date.parse(d) + n * 864e5).toISOString().slice(0, 10);
    export const mondayOf = () => '2026-12-21'; export const useMeals = () => ({ data: globalThis.menu });`,
  '@/domain/notes': 'export const dateLabel = (d) => d;',
  '@/v2/parent/data': `export const md = (d) => d; export const useChild = () => ({ child: { id: 'c', classroom_id: 'room', display_name: '하늘' } });`,
  '@/v2/parent/NoteV2': 'export const MealPhotoOf = () => null;',
  '@/v2/parent/ParentV2Layout': 'export const BackTop = () => null;',
});
const event = { date: '2026-12-24', end_date: '2026-12-31', title: '겨울방학', closed: true };
const cal = { closed_days: ['2026-12-24', '2026-12-25'], items: [event] };
const menu = ['21', '22', '23'].map((d) => ({ date: `2026-12-${d}`, missing: [], meals: [{ meal: '점심', dishes: [{ name: `밥${d}`, numbers: [], names: {} }] }] }));

test('식단이 사흘만 와도 다섯 요일이 모두 보이고 쉬는 날에는 이름이 붙어요', () => {
  const html = draw({ cal, menu });
  const tabs = html.match(/aria-label="요일".*?<\/div>/)[0];
  assert.equal(tabs.split('role="tab"').length - 1, 5);
  assert.match(tabs, /class="off"[^>]*><span>목<\/span><b>24<\/b><small>겨울방학<\/small>.*<span>금 · 오늘<\/span><b>25<\/b><small>성탄절<\/small>/);
  assert.match(html, /밥21/); /* 오늘이 쉬는 날이고 남은 식단이 없으면 첫 식단부터 */
});

test('모두 쉬는 주는 쉰다고, 달력을 못 읽으면 쉬는 날이라고 하지 않아요', () => {
  const all = [21, 22, 23, 24, 25].map((d) => `2026-12-${d}`);
  assert.match(draw({ cal: { closed_days: all, items: [] }, menu: [] }), /쉬는 날<\/p>.*원이 쉬는 날이라 식단이 없어요/);
  const unknown = draw({ cal: undefined, menu: [] });
  assert.match(unknown, /등록된 식단이 없어요/);
  assert.doesNotMatch(unknown, /쉬는 날/);
});

test('이름은 해마다 같은 공휴일, 원 일정 순으로 찾고 모르면 쉬는 날이라고 해요', () => {
  assert.equal(closedName('2027-01-01', [event]), '신정');
  assert.equal(closedName('2026-12-28', [event]), '겨울방학');
  assert.equal(closedName('2027-02-08'), '쉬는 날');
});

test('음식 옆에는 알레르기 재료 이름만, 모르는 번호는 번호와 확인 중을 보여 줘요', () => {
  const dishes = [{ name: '스파게티', numbers: [2, 6], names: { 2: '우유', 6: '밀' } }, { name: '수프', numbers: [19], names: { 19: null } }, { name: '사과', numbers: [], names: {} }];
  const html = draw({ cal, menu: [{ date: '2026-12-21', missing: [], meals: [{ meal: '점심', dishes }] }] });
  assert.match(html, /<dt>점심<\/dt>.*스파게티<small> 우유, 밀<\/small>.*수프<small> 19번 원에 확인 중<\/small>.*<p>사과<\/p>.*알레르기 재료예요/);
  assert.doesNotMatch(html, /알레르기 표시 없음/);
  const bare = draw({ cal, menu: [{ date: '2026-12-21', missing: [], meals: [{ meal: '점심', dishes }, { meal: '오후 간식', dishes: [dishes[2]] }] }] });
  assert.match(bare, /<dt>오후 간식<\/dt>.*<p>사과<\/p><p><small>알레르기 표시 없음<\/small><\/p>/);
});

test('식단표 원문은 우리 반이 보는 식단표만 최신순으로 접어 두고, 없으면 줄도 없어요', () => {
  const doc = (id, effective_from, more) => ({ id, doc_type: 'menu', status: 'active', title: id, effective_from, classroom_ids: [], ...more });
  const html = draw({ cal, menu, docs: [doc('old', '2026-12-01'), doc('new', '2027-01-04', { classroom_ids: ['room'] }), doc('other', '2026-12-28', { classroom_ids: ['x'] }), doc('letter', '2026-12-28', { doc_type: 'notice' })] });
  assert.match(html, /<details[^>]*><summary><b>식단표 원문<\/b><span>2개.*notice\/new\?from=meals.*notice\/old\?from=meals/);
  assert.doesNotMatch(html, /notice\/(other|letter)/);
  const many = [1, 2, 3, 4, 5, 6, 7].map((n) => doc(`d${n}`, `2026-12-0${n}`));
  assert.match(draw({ cal, menu, docs: many }), /notice\/d3\?.*2개 더 보기/);
  assert.doesNotMatch(draw({ cal, menu, docs: many }), /notice\/d2\?/);
  assert.doesNotMatch(draw({ cal, menu, docs: [] }), /식단표 원문/);
});
