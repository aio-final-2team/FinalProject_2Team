import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const draw = (await fixture(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MenuReview } from '@/components/MenuReview';
  export const draw = (review) => { globalThis.review = review; return renderToStaticMarkup(<MenuReview id="d" />); };
`, {
  '@tanstack/react-query': 'export const useMutation = () => ({}); export const useQueryClient = () => ({});',
  '@/api/client': 'export const api = () => {}; export class ApiError extends Error {}',
  '@/api/documents': `export const useDocument = () => ({ data: { id: 'd', chunks: [], menu_review: globalThis.review } });`,
  '@/components/AllergyQuestions': 'export const AllergyQuestions = () => <p>알레르기 물음</p>;',
})).draw;
const row = { id: 'r', day: '2027-01-11', meal: '점심', status: 'pending', legend: {}, dishes: [{ name: '밥', marks: '' }], evidence: {} };
const review = (more) => ({ state: 'ready', editable: true, questions: [], rows: [row], ...more });

test('잘 읽은 식단은 한 줄로 접어 두고, 알레르기 물음은 그대로 보여요', () => {
  assert.match(draw(review()), /^<section[^>]*><details><summary[^>]*>스케줄 에이전트가 읽은 식단.*원문과 맞는지 보고, 다르면 고쳐 주세요/);
  assert.doesNotMatch(draw(review()), /확인 전|확인함/);
  assert.match(draw(review({ rows: [{ ...row, status: 'confirmed' }] })), /<summary[^>]*>스케줄 에이전트가 읽은 식단.*확인함/);
  assert.match(draw(review({ questions: [{ item: '키위', foods: [] }] })), /^<p>알레르기 물음/);
  assert.equal(draw(review({ editable: false })), '');
});

test('못 읽은 날이나 다른 자료와 다른 날은 접지 않고 보여요', () => {
  assert.match(draw(review({ rows: [row, { ...row, id: 'u', status: 'unread' }] })), /^<section.*확인할 식단이 있어요.*못 읽음/);
  assert.match(draw(review({ alternatives: [{ ...row, title: '다른 식단표' }] })), /^<section.*다른 자료와 달라요.*이 자료가 맞아요/);
});
