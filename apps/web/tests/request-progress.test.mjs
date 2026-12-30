import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isCancelled, progressTimes } = await fixture(`export { isCancelled, progressTimes } from '@/domain/status';`);

test('[TEST] W-9 취소 이력과 표시 문구로 현재 거절을 덮지 않는다', () => {
  assert.ok(isCancelled({ status: 'rejected', resolution: 'cancelled', status_label: '보호자가 취소했어요' }));
  assert.ok(!isCancelled({ status: 'rejected', resolution: 'rejected', status_label: '취소함' }));
  assert.ok(!isCancelled({ status: 'needs_info', cancellations: [{}], status_label: '상담 취소됨' }));
});

test('[TEST] W-10 첫 예약과 완료 시각은 단계로만 읽는다', () => {
  assert.deepEqual(progressTimes('09:00', [
    {stage:'review', label:'선생님 확인 중', at:'09:01'},
    {stage:'answered', label:'예약이 확정됐어요', at:'10:00'},
    {stage:'answered', label:'답변 도착', at:'11:00'},
    {stage:'closed', label:'처리 끝', at:'12:00'}
  ]), ['09:00', undefined, '10:00', '12:00']);
  assert.equal(progressTimes('09:00', [{label:'예약 확정', at:'11:00'}])[2], undefined);
});
test('[TEST] U40 다시 예약한 상담은 마지막 확정 시각을 보여요',()=>{
  const line=[{stage:'answered',at:'10:00'},{stage:'review',at:'11:00'},{stage:'answered',at:'12:00'}];
  assert.equal(progressTimes('09:00',line,true)[2],'12:00');
  assert.equal(progressTimes('09:00',line)[2],'10:00');
});
