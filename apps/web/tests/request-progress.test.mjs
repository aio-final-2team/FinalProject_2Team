import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isCancelled } = await fixture(`export { isCancelled } from '@/domain/status';`);

test('[TEST] W-9 취소 이력과 표시 문구로 현재 거절을 덮지 않는다', () => {
  assert.ok(isCancelled({ status: 'rejected', resolution: 'cancelled', status_label: '보호자가 취소했어요' }));
  assert.ok(!isCancelled({ status: 'rejected', resolution: 'rejected', status_label: '취소함' }));
  assert.ok(!isCancelled({ status: 'needs_info', cancellations: [{}], status_label: '상담 취소됨' }));
});
