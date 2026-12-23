import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

const { weekMeals } = await fixture(`export { weekMeals } from '@/api/meals';`, {
  '@/api/client': 'export const api = () => {};',
  '@/api/documents': 'export const useDocuments = () => {};',
});
const menu = (filename, title, effective_from) => ({ title, effective_from, chunks: [{
  content: readFileSync(new URL(`../../../data/fixtures/kg-demo-01/menu/${filename}.md`, import.meta.url), 'utf8'),
}] });

test('같은 급식 날짜는 최신 메뉴를 쓰고 별도 오전 간식표는 요일로 합쳐요', () => {
  const original = menu('MN-2026-W52', '12월 4주 점심 식단표', '2026-12-14');
  const morning = menu('MN-2026-12-SNACK', '12월 오전 간식표 (12/01~12/23)', '2026-12-01');
  const corrected = { ...original, chunks: [{ content: '| 12-23(수) | 정정한 점심 | 오후 간식 |' }] };
  const meals = weekMeals([corrected, original, morning], '2026-12-21', '2026-12-25');
  assert.deepEqual(meals.find((meal) => meal.date === '2026-12-23'), {
    date: '2026-12-23', label: '12/23(수)', lunch: '정정한 점심', snack: '오후 간식', morning: '두유⑤, 떡',
  });
  assert.equal(meals.length, 3);
});
