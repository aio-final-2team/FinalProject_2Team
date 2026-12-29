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

const food = (name, absent = null) => ({ day: '2026-12-29', meal: '점심', name, absent, answer: null });

test('[TEST] 번호가 빠진 음식은 무슨 번호가 없는지 바로 알려 주고 물어요', () => {
  const ask = (...foods) => html([{ item: '난류', suggested: [], foods: foods.map(name => food(name, '난류 번호(①)')) }]);
  assert.match(ask('메추리알장조림'), /메추리알장조림에 난류 번호\(①\)가 안 적혀 있어요\. ‘난류’ 들어가나요\?.*들어가요/);
  assert.equal(ask('메추리알장조림', '달걀말이').match(/ · 난류 번호\(①\)가 안 적혀 있어요/g).length, 2);
});

test('[TEST] 물은 음식은 추천이 없어도 접지 않고 다 보이고, 미리 골라 두지 않아요', () => {
  const page = html([{ item: '견과류', suggested: ['멸치볶음'], foods: ['맑은국', '멸치볶음', '쌀밥'].map(food) }]);
  assert.doesNotMatch(page, /<details|checked|hidden/);
  assert.deepEqual(page.match(/맑은국|멸치볶음|쌀밥|추천/g), ['멸치볶음', '추천', '맑은국', '쌀밥']);
  assert.equal(page.match(/type="checkbox"/g).length, 4); // 음식 셋과 '모르겠어요'
});
