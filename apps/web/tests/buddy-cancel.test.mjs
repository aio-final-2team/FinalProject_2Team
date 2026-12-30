import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { classifyCancelTargets } = await fixture(
  `export { classifyCancelTargets } from '@/v2/parent/BuddyCancel';`,
  {
    '@tanstack/react-query': 'export const useMutation = () => ({}), useQueryClient = () => ({});',
    '@/api/client': 'export const api = () => Promise.resolve({}), ApiError = class extends Error {};',
    '@/api/requests': 'export const TYPE_LABEL = { medication: "투약", pickup: "하원", consultation: "상담", inquiry: "문의", complaint: "민원" }, useMyRequests = () => ({});',
    '@/v2/parent/BuddyFound': 'export const dayFull = x => x;',
    '@/v2/parent/data': 'export const md = x => x;',
  },
);

const NOW = Date.parse('2026-12-30T14:00:00+09:00');
const mk = (over) => ({
  id: 'r1',
  type: 'pickup',
  title: '[TEST] 할머니 하원',
  status: 'received',
  status_label: '접수됨',
  updated_at: '2026-12-30T13:00:00+09:00',
  next_action: null,
  hold_until: null,
  child_id: 'child-a',
  care_date: '2026-12-30',
  ...over,
});

test('[TEST] 취소 가능한 부탁 1건과 2건(justSent 우선)을 올바르게 분류해요', () => {
  const one = classifyCancelTargets([mk({ id: 'p1' })], { childId: 'child-a', multiChild: false, kind: 'pickup', now: NOW });
  assert.deepEqual(one.cancelable.map((r) => r.id), ['p1']);

  const two = classifyCancelTargets(
    [
      mk({ id: 'm1', type: 'medication', updated_at: '2026-12-30T13:50:00+09:00' }),
      mk({ id: 'p1', type: 'pickup', updated_at: '2026-12-30T12:00:00+09:00' }),
    ],
    { childId: 'child-a', multiChild: false, kind: 'any', justSentId: 'p1', now: NOW },
  );
  assert.deepEqual(two.cancelable.map((r) => r.id), ['p1', 'm1']);

  const onlyMed = classifyCancelTargets(
    [mk({ id: 'm1', type: 'medication' }), mk({ id: 'p1', type: 'pickup' })],
    { childId: 'child-a', multiChild: false, kind: 'medication', now: NOW },
  );
  assert.deepEqual(onlyMed.cancelable.map((r) => r.id), ['m1']);
});

test('[TEST] 이미 완료·시작된 부탁은 irreversible, 취소된 부탁은 alreadyCancelled, 다른 아이는 제외해요', () => {
  const items = [
    mk({ id: 'done-med', type: 'medication', status: 'completed' }),
    mk({ id: 'past-cs', type: 'consultation', status: 'sent_or_booked', consult_start: '2026-12-30T13:00:00+09:00' }),
    mk({ id: 'future-cs', type: 'consultation', status: 'sent_or_booked', consult_start: '2026-12-30T16:00:00+09:00' }),
    mk({ id: 'cancelled-p', type: 'pickup', status: 'rejected', resolution: 'cancelled' }),
    mk({ id: 'open-inq', type: 'inquiry', status: 'assigned' }),
    mk({ id: 'other-kid', type: 'pickup', child_id: 'child-b' }),
  ];
  const res = classifyCancelTargets(items, { childId: 'child-a', multiChild: true, kind: 'any', now: NOW });
  assert.deepEqual(res.cancelable.map((r) => r.id), ['future-cs']);
  assert.deepEqual(res.irreversible.map((r) => r.id).sort(), ['done-med', 'past-cs']);
  assert.deepEqual(res.alreadyCancelled.map((r) => r.id), ['cancelled-p']);
  assert.deepEqual(res.openOther.map((r) => r.id), ['open-inq']);
});
