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
