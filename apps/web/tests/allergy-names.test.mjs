import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 알레르기 번호 풀이(12/29 #740). 서버가 준 이름만 쓰고 화면이 짐작하지 않아요. */
const { mealLegend } = await fixture(`export * from '@/v2/parent/allergy';`);
const day = (...names) => ({ date: '2027-01-04', missing: [], meals: [{ meal: '점심', dishes: names.map((n) => ({ name: '음식', marks: '', numbers: Object.keys(n).map(Number), names: n })) }] });

test('주간 식단은 서버가 준 이름을 번호 순서로 써요', () => {
  assert.equal(mealLegend([day({ 6: '밀', 5: '대두' }), day({ 13: '땅콩' })]), '알레르기 유발 식품 번호: ⑤대두 ⑥밀 ⑬땅콩');
  assert.equal(mealLegend([day({})]), null);
});

test('이름을 못 정했거나 자료마다 다르면 짐작하지 않고 확인 중이라고 써요', () => {
  assert.equal(mealLegend([day({ 2: null, 5: '대두' })]), '알레르기 유발 식품 번호: ②(원에 확인 중) ⑤대두');
  assert.equal(mealLegend([day({ 2: '우유' }), day({ 2: '땅콩' })]), '알레르기 유발 식품 번호: ②(원에 확인 중)');
});

test('알림장은 식단 줄에 적힌 번호만 쓰고, 서버가 모르는 번호는 확인 중이라고 써요', () => {
  assert.equal(mealLegend([day({ 2: '우유', 5: '대두' })], '점심: 크림수프②⑥'), '알레르기 유발 식품 번호: ②우유 ⑥(원에 확인 중)');
  assert.equal(mealLegend([], '점심: 크림수프②⑥'), null);
});
