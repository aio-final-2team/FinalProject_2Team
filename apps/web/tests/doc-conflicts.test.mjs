import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 자료마다 다르게 적힌 곳은 자료를 세우지 않고 그 줄만 사람이 고른다(4-1). */
const { draw } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { DocConflicts } from '@/components/DocConflicts';
  export const draw = (doc) => { globalThis.doc = { id: 'new', ...doc }; return renderToStaticMarkup(<DocConflicts id="new" />); };
`, {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => {};',
  '@/api/documents': 'export const useDocument = () => ({ data: globalThis.doc });',
  '@tanstack/react-query': 'export const useQueryClient = () => ({}); export const useMutation = () => ({ mutate() {} });',
});
const question = (more) => ({ comparison: 'done', conflicts: [{ id: 'q', label: '재롱잔치', choice: null, can_choose: true, lines: [
  { side: 'new', document_id: 'new', document_title: '[TEST] 새 안내', quote: '재롱잔치는 12월 17일이에요', value: '12월 17일' },
  { side: 'old', document_id: 'old', document_title: '[TEST] 12월 일정', quote: '재롱잔치 12/18(금)', value: '12/18(금)' }], ...more }] });

test('두 자료의 원문 줄과 고르는 단추 셋을 보여 줘요', () => {
  const html = draw(question());
  assert.match(html, /새 자료 · \[TEST\] 새 안내.*재롱잔치는 <b>12월 17일<\/b>이에요.*원래 자료 · \[TEST\] 12월 일정.*<b>12\/18\(금\)<\/b>/);
  assert.match(html, /새 자료가 맞아요.*원래 게 맞아요.*둘 다 맞아요, 다른 행사예요/);
});

test('고를 수 없는 사람에게는 원장님이 고른다고 알려요', () => {
  const html = draw(question({ can_choose: false }));
  assert.match(html, /원장님이 골라요/);
  assert.doesNotMatch(html, /<button/);
});

test('고른 뒤에는 무엇으로 정했는지만 남겨요', () => {
  const html = draw(question({ choice: 'both' }));
  assert.match(html, /재롱잔치 · 서로 다른 행사라 둘 다 맞다고 정했어요/);
  assert.doesNotMatch(html, /<button|12월 17일/);
});

test('맞춰 보는 중이면 기다리게 하고, 못 맞춰 봤으면 다시 맞춰 보게 해요', () => {
  assert.match(draw({ comparison: 'waiting', conflicts: [] }), /맞춰 보는 중이에요/);
  assert.match(draw({ comparison: 'failed', conflicts: [] }), /못 맞춰 본 곳이 있어요.*<button[^>]*>다시 맞춰 보기/);
  assert.equal(draw({ comparison: 'done', conflicts: [] }), '');
});
