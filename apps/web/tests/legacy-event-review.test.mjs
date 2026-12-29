import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture, shells } from './render.mjs';

test('옛 행사 물음은 어긋난 날짜와 요일의 까닭을 함께 보여요', async () => {
  const { lines } = await fixture(`import { eventConflictLines } from '@/features/reviews/ReviewsPage';
    export const lines = (work) => eventConflictLines({target:{work_type:work},event_check:{conflicts:[
      {kind:'weekday',date:'2026-12-25',written:'목',weekday:'금'},
      {kind:'date',dates:['2026-12-25','2026-12-26']}]}});`, {
    ...shells,
    '@/components/StateView': 'export const StateView = () => null; export const SkeletonRows = StateView;',
    '@/components/ScreenTop': 'export const ScreenTop = () => null;',
    '@/components/Toast': 'export const useToast = () => () => {};',
  });
  assert.deepEqual(lines('event_check'), ['2026-12-25: 통신문에는 목요일, 실제는 금요일이에요.',
    '일정 자료의 날짜가 달라요: 2026-12-25 · 2026-12-26']);
  assert.deepEqual(lines('correction'), []);
  assert.deepEqual(lines('consultation'), []);
});
