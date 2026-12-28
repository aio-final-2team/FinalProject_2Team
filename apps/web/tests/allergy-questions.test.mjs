import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { html } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { AllergyQuestions } from '@/components/AllergyQuestions';
  export const html = (questions) => renderToStaticMarkup(<AllergyQuestions doc={{ id: 'd1' }} questions={questions} />);
`, {
  '@tanstack/react-query': 'export const useQueryClient = () => ({}), useMutation = () => ({});',
  '@/api/client': 'export const api = () => {}; export class ApiError extends Error {}',
});

test('[TEST] 물은 음식은 추천이 없어도 접지 않고 다 보이고, 미리 골라 두지 않아요', () => {
  const food = (name) => ({ day: '2026-12-29', meal: '점심', name, answer: null });
  const page = html([{ item: '견과류', suggested: ['멸치볶음'], foods: ['맑은국', '멸치볶음', '쌀밥'].map(food) }]);
  assert.doesNotMatch(page, /<details|checked|hidden/);
  assert.deepEqual(page.match(/맑은국|멸치볶음|쌀밥|추천/g), ['멸치볶음', '추천', '맑은국', '쌀밥']);
  assert.equal(page.match(/type="checkbox"/g).length, 4); // 음식 셋과 '모르겠어요'
});
