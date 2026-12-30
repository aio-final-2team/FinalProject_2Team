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
  assert.match(ask('메추리알장조림'), /메추리알장조림에 난류 번호\(①\)가 안 적혀 있어요\. ‘난류’ 들어가나요\?.*안 들어가요/);
  assert.equal(ask('메추리알장조림', '달걀말이').match(/ · 난류 번호\(①\)가 안 적혀 있어요/g).length, 2);
});

test('[TEST] 물은 음식은 접지 않고 다 보이고, 답하기 전에는 모두 아직 모름이에요', () => {
  const page = html([{ item: '견과류', suggested: ['멸치볶음'], foods: ['맑은국', '멸치볶음', '쌀밥'].map(name => food(name)) }]);
  assert.doesNotMatch(page, /<details|checked|hidden|aria-pressed="true"/);
  assert.deepEqual(page.match(/<\/b>|맑은국<|멸치볶음<|쌀밥<|들어갈 것 같아요/g).filter(t => t !== '</b>'), ['들어갈 것 같아요', '멸치볶음<', '맑은국<', '쌀밥<']);
  assert.equal(page.match(/>아직 모름</g).length, 3);
  assert.match(page, /나머지 2개에는 안 들어가요/); // AI가 짚은 음식은 한 번에 답하는 단추에서 빠져요
});

test('[TEST] 같은 이름이라도 새로 더해진 날이 있으면 다시 물어요', () => {
  const page = html([{ item: '키위', suggested: [], foods: [{ ...food('화채'), answer: 'no' }, { ...food('화채'), day: '2026-12-30' }, { ...food('쌀밥'), answer: 'no' }] }]);
  assert.match(page, /화채<.*>아직 모름<.*쌀밥<.*>안 들어가요</);
});

const menu = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MealList } from '@/v2/WeekPlan';
  export const html = (meals) => renderToStaticMarkup(<MealList meals={meals} unknown="원에 확인 중" />);
`, { 'react-router': 'export const Link = "a";', '@tanstack/react-query': 'export const useQuery = () => ({});', '@/api/documents': 'export const useDocuments = () => ({}), DOC_TYPE_LABEL = {};',
  '@/api/staff': 'export const calendarQuery = () => ({});', '@/app/session': 'export const useSession = () => ({});', '@/api/client': 'export const api = () => {};' });

test('[TEST] 식단표는 모르는 음식을 모른다고 적고, 확인된 음식은 들어간다고 적어요', () => {
  const page = menu.html([{ meal: '점심', dishes: [{ name: '김밥 도시락', marks: '', numbers: [], names: {} }], allergy: [
    { item: '우유', answer: 'yes', foods: ['김밥 도시락'] }, { item: '달걀', answer: 'unknown', foods: ['김밥 도시락', '귤'] }] }]);
  assert.match(page, /우유 들어가요 · 김밥 도시락<.*달걀 아직 확인 안 됐어요 · 김밥 도시락, 귤</);
});
