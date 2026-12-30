import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { classifyCancelTargets, CancelCard, canLinkPrev } = await fixture(
  `export { classifyCancelTargets, CancelCard, canLinkPrev } from '@/v2/parent/BuddyCancel';`,
  {
    '@tanstack/react-query': 'export const useMutation = () => ({ isPending: false, mutate: () => {} }), useQueryClient = () => ({ invalidateQueries: () => {} });',
    '@/api/client': 'export const api = () => Promise.resolve({}), ApiError = class extends Error {};',
    '@/api/requests': 'export const TYPE_LABEL = { medication: "투약", pickup: "하원", consultation: "상담", inquiry: "문의", complaint: "민원" }, useMyRequests = () => ({ isPending: false, data: { items: globalThis.myCancelItems ?? [] } });',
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

test('[TEST] #1: 형제 복사본(copied_from)은 함께 묶고, 다른 아이 이름을 쓰면 그 아이만 고르며 다자녀는 아이 이름을 표시해요', () => {
  const kids = [{ id: 'child-a', display_name: '첫째' }, { id: 'child-b', display_name: '둘째' }];
  const items = [
    mk({ id: 'm-a', type: 'medication', child_id: 'child-a', child_name: '첫째', title: '[TEST] 감기약 5ml' }),
    mk({ id: 'm-b', type: 'medication', child_id: 'child-b', child_name: '둘째', copied_from: 'm-a', title: '[TEST] 감기약 5ml' }),
  ];
  const copied = classifyCancelTargets(items, {
    childId: 'child-a', multiChild: true, kind: 'medication', justSentId: 'm-a', text: '아까 그거 취소해 주세요', kids, now: NOW,
  });
  assert.deepEqual(copied.cancelable.map((r) => r.id), ['m-a', 'm-b']);

  const separate = [
    mk({ id: 'p-a', type: 'pickup', child_id: 'child-a', child_name: '첫째', title: '[TEST] 첫째 하원' }),
    mk({ id: 'p-b', type: 'pickup', child_id: 'child-b', child_name: '둘째', title: '[TEST] 둘째 하원' }),
  ];
  const named = classifyCancelTargets(separate, {
    childId: 'child-a', multiChild: true, kind: 'pickup', text: '둘째 하원 취소해 주세요', kids, now: NOW,
  });
  assert.deepEqual(named.cancelable.map((r) => r.id), ['p-b']);

  // 둘째에게 열린 하원이 없는데 '둘째 하원 취소'라고 하면 첫째 것을 대신 띄우면 안 돼요.
  const namedEmpty = classifyCancelTargets([separate[0]], {
    childId: 'child-a', multiChild: true, kind: 'pickup', text: '둘째 하원 취소해 주세요', kids, now: NOW,
  });
  assert.deepEqual(namedEmpty.cancelable, []);

  // CancelCard는 다자녀일 때 아이 이름을 붙여서 보여 줘요.
  globalThis.myCancelItems = items;
  const html = renderToStaticMarkup(createElement(CancelCard, {
    ids: ['m-a', 'm-b'], text: '취소해 주세요', multiChild: true, onTellTeacher: () => {},
  }));
  assert.match(html, /첫째/);
  assert.match(html, /둘째/);
});

test('[TEST] #3·#4·#5: 지난 날 제외, 5건 초과 안내, 오늘 완료 안내, prev 허용 규칙, 반려·시작된 상담 차단을 지켜요', () => {
  const items = [
    mk({ id: 'past-med', type: 'medication', care_date: '2026-12-29', status: 'assigned' }),
    mk({ id: 'today-done', type: 'medication', care_date: '2026-12-30', status: 'completed' }),
    ...Array.from({ length: 6 }, (_, i) =>
      mk({ id: `fut-${i}`, type: 'medication', care_date: `2026-12-31`, updated_at: `2026-12-30T1${i}:00:00+09:00` }),
    ),
  ];
  const res = classifyCancelTargets(items, { childId: 'child-a', multiChild: false, kind: 'medication', now: NOW });
  assert.equal(res.cancelable.some((r) => r.id === 'past-med'), false, '어제 미완료 약은 취소 대상에서 빠져야 해요');
  assert.equal(res.cancelable.length, 5);
  assert.equal(res.totalCancelable, 6);
  assert.equal(res.moreCount, 1);
  assert.equal(res.completedToday?.id, 'today-done');

  // #3: prev는 completed·rejected일 때만 허용해요.
  assert.equal(canLinkPrev({ status: 'completed' }), true);
  assert.equal(canLinkPrev({ status: 'rejected' }), true);
  assert.equal(canLinkPrev({ status: 'sent_or_booked' }), false);
  assert.equal(canLinkPrev({ status: 'needs_info' }), false);
  assert.equal(canLinkPrev({ status: 'received' }), false);

  // #5: 반려(staff rejected)·시작된 상담·상태 변경된 상담은 차단 표시하고 취소 단추를 숨겨요.
  globalThis.myCancelItems = [
    mk({ id: 'rej-staff', type: 'medication', status: 'rejected' }),
    mk({ id: 'cs-started', type: 'consultation', status: 'sent_or_booked', consult_start: '2020-01-01T00:00:00Z' }),
    mk({ id: 'cs-resched', type: 'consultation', status: 'needs_info', consult_start: '2026-12-31T15:00:00+09:00' }),
  ];
  const html = renderToStaticMarkup(createElement(CancelCard, {
    ids: ['rej-staff', 'cs-started', 'cs-resched'], text: '취소', moreCount: 2, onTellTeacher: () => {},
  }));
  assert.doesNotMatch(html, />취소하기</);
  assert.doesNotMatch(html, /상담 취소하러 가기/);
  assert.match(html, /2건 더 있어요/);
});
