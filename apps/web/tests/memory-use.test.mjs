import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 선생님 AI 기억(12/29). 서버가 초안에 실제로 꺼내 쓰는 것만 '쓰는 기억'이에요. */
const { hoursText, splitMemories, whyIdle } = await fixture(`export * from '@/domain/memoryUse';`);
const row = (id, kind, status, more = {}) => ({ id, kind, content: '', structured: status ? { status } : {}, created_at: '', ...more });

test('말투와 켠 규칙, 쓰는 중인 답만 쓰는 기억이에요', () => {
  const { used, idle } = splitMemories([row(1, 'tone'), row('a', 'rule', 'active'), row('b', 'rule', 'proposed'), row('c', 'saved_answer', 'active'), row('d', 'saved_answer', 'off'), row(2, 'rejection_reason'), row(3, 'preference'), row(4, 'tone', null, { confirm_status: 'discarded' })]);
  assert.deepEqual(used.map((u) => [u.kind, u.items.map((i) => i.id)]), [['rule', ['a']], ['tone', [1]], ['saved_answer', ['c']]]);
  assert.deepEqual(idle.map((i) => i.id), ['b', 'd', 2, 3]);
});

test('쓰지 않는 까닭은 규칙과 답에만 적어요', () => {
  assert.equal(whyIdle(row('b', 'rule', 'proposed')), '받은함에서 켤지 정해 주세요');
  assert.equal(whyIdle(row('d', 'saved_answer', 'off')), '꺼짐');
  assert.equal(whyIdle(row('e', 'saved_answer', 'invalidated')), '근거 자료가 바뀌어 더 쓰지 않아요');
  assert.equal(whyIdle(row(2, 'rejection_reason')), '');
});

test('상담 시간 규칙은 서버가 준 시각과 요일만 읽어요', () => {
  const rule = (structured) => ({ ...row('h', 'rule', 'active'), reason_code: 'slot_unavailable', structured });
  assert.equal(hoursText(rule({ after: '14:00', before: '17:00' })), '14:00 ~ 17:00');
  assert.equal(hoursText(rule({ after: '15:00', weekdays: [2, 0] })), '월, 수요일 15:00부터');
  assert.equal(hoursText(rule({ before: '17:00' })), '17:00까지');
  assert.equal(hoursText(rule({ after: '오후' })), null);
});

test('꺼 둔 상담 시간은 AI 기억에 보이지 않아요', () => {
  const hours = (status) => ({ ...row('h', 'rule', status), reason_code: 'slot_unavailable' });
  assert.deepEqual(splitMemories([hours('off')]), { used: [], idle: [] });
  assert.equal(splitMemories([hours('active')]).used.length, 1);
});

test('상담실 규칙은 켜도 읽는 곳이 없어 아직 쓰지 않는 기억이에요', () => {
  const room = { ...row('r', 'rule', 'active'), reason_code: 'room_unavailable' };
  const { used, idle } = splitMemories([room]);
  assert.deepEqual([used.length, idle.map((i) => i.id)], [0, ['r']]);
  assert.equal(whyIdle(room), '아직 상담 후보에 반영하지 못해요');
});
