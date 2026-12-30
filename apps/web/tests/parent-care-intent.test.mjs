import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('분명한 투약·하원 부탁만 확인 카드로 이어가고, 섞인 질문은 덮어쓰지 않아요', async () => {
  const { explicitCareRequest } = await fixture(`export {explicitCareRequest} from '@/v2/parent/careIntent';`, {
    '@/api/staff': 'export const kstDate = (n) => n === 1 ? "2026-12-31" : "2026-12-30";',
  });
  assert.deepEqual(explicitCareRequest('오늘 해열제 투약 부탁드려요.'), { kind: 'medication', date: '2026-12-30' });
  assert.deepEqual(explicitCareRequest('내일은 할머니가 데리러 가요.'), { kind: 'pickup', date: '2026-12-31' });
  assert.deepEqual(explicitCareRequest('오늘 16:45에 하원할게요.'), { kind: 'pickup', date: '2026-12-30' });
  assert.equal(explicitCareRequest('내일 준비물이 뭐예요? 오늘 16:45에 하원할게요.'), null);
  assert.equal(explicitCareRequest('오늘 투약했는지 알려 줘.'), null);
  assert.equal(explicitCareRequest('1월 4일 투약 부탁드려요.'), null);
  assert.equal(explicitCareRequest('모레 투약 부탁드려요.'), null);
  assert.equal(explicitCareRequest('오늘 하원 요청 취소해 주세요.'), null);
});
