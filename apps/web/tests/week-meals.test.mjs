import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { mealSummary } = await fixture(`export { mealSummary } from '@/api/meals';`, {
  '@/api/client': 'export const api = () => {};',
  '@/app/session': 'export const useSession = () => ({});',
});

test('[TEST] 날짜별 장부의 음식과 번호를 그대로 보여 줘요', () => {
  const day = { date: '2026-12-23', meals: [
    {meal:'점심', dishes:[{name:'백김치', marks:'9'}, {name:'두부', marks:'⑤'}]},
    {meal:'오전 간식', dishes:[{name:'우유', marks:'②'}]},
  ] };
  assert.deepEqual(mealSummary(day), {date:day.date,label:'12/23(수)',lunch:'백김치9, 두부⑤',morning:'우유②',snack:''});
  assert.equal(mealSummary({...day, meals:[]}).lunch, '점심 확인 중');
});

test('[TEST] 보완 재료와 원문의 번호 유무를 구별해요', async () => {
  const { NO_MARK, noMark, allergyLine } = await fixture(`export { NO_MARK, noMark, allergyLine } from '@/api/meals';`, {
    '@/api/client': 'export const api = () => {};',
    '@/app/session': 'export const useSession = () => ({});',
  });
  const meal = {meal:'점심', dishes:[{name:'볶음밥', numbers:[]}],
    allergy:[{item:'새우', answer:'yes', foods:['볶음밥']}]};
  assert.equal(noMark(meal), true);
  assert.equal(NO_MARK, '원문에 알레르기 번호가 없어요');
  assert.match(allergyLine(meal.allergy[0]), /새우 들어가요/);
});
