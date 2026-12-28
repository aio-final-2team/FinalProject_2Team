import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { showText } = await fixture(`export { showText } from '@/domain/wording';`);
test('[TEST] W-20 제목 뒤 취소와 요약의 물음표를 보존한다', () => {
  assert.ok(showText('오늘 하원 취소할게요', '오늘 하원'));
  assert.ok(showText('내일 쉬나요?', '내일 쉬나요'));
  assert.ok(!showText('같은 글', '제목', '같은 글'));
});

test('[TEST] W-24 칩 이름을 바꿔도 선택한 코드로 보낸다', async () => {
  const { useCardAction } = await fixture(`export { useCardAction } from '@/api/cards';`, {
    '@tanstack/react-query': 'export const useQueryClient = () => ({}), useQuery = useQueryClient, useQueries = useQuery, useMutation = opts => opts;',
    '@/api/client': 'export const uuid = () => "", api = (_, init) => JSON.parse(init.body);',
    '@/api/stream': 'export const useLiveStream = () => {};',
    '@/app/session': 'export const useSession = () => ({});',
  });
  const send = body => useCardAction('id', 'teacher').mutationFn({body,card:{version:3}});
  const rejected = await send({action:'reject_time', reasonCode:'slot_unavailable', reason:'연장반 당직'});
  assert.equal(rejected.reason_code, 'slot_unavailable');
  assert.equal(rejected.decision, 'reject');
  assert.equal((await send({action:'reclassify',risk:'urgent',riskCategory:'child_safety',reason:'즉시 확인'})).risk_category, 'child_safety');
});
