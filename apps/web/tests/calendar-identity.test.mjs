import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { calendarConflicts } = await fixture(`export { calendarConflicts } from '@/domain/calendar';`);
const row = (more = {}) => ({ conflict: true, title: '[TEST] 졸업 여행', ...more });

test('[TEST] 같은 제목·날짜라도 서버 충돌 번호가 다르면 따로 남겨요', () => {
  const items = [row({ conflict_group_id: 'a' }), row({ conflict_group_id: 'b' })];
  assert.deepEqual(calendarConflicts(items).map((g) => g.items), [[items[0]], [items[1]]]);
});

test('[TEST] 제목이 달라도 같은 서버 번호의 출처를 한 묶음에 보관해요', () => {
  for (const field of ['conflict_group_id', 'event_id', 'candidate_id']) {
    const items = [row({ [field]: 'same' }), row({ [field]: 'same', title: '[TEST] 수료식' })];
    const groups = calendarConflicts(items);
    assert.equal(groups.length, 1);
    assert.equal(groups[0].event, items[0]);
    assert.deepEqual(groups[0].items, items);
  }
});

test('[TEST] 충돌 번호·행사 번호·후보 번호 순서를 지키고 서로 다른 번호 칸을 섞지 않아요', () => {
  const items = [row({ conflict_group_id: 'same', event_id: 'e1', candidate_id: 'c1' }),
    row({ conflict_group_id: 'same', event_id: 'e2', candidate_id: 'c2' }),
    row({ event_id: 'same', candidate_id: 'c1' }), row({ candidate_id: 'same' })];
  assert.deepEqual(calendarConflicts(items).map((g) => g.items), [items.slice(0, 2), [items[2]], [items[3]]]);
});

test('[TEST] 번호 없는 옛 행은 제목·자료·위치가 같아도 각각 남겨요', () => {
  const old = row({ document_id: 'doc', location: '본문' });
  assert.deepEqual(calendarConflicts([old, old]).map((g) => g.key), ['row:0', 'row:1']);
});

test('[TEST] 충돌 없는 행과 빈 응답은 확인 건수에 넣지 않아요', () => {
  const conflict = row({ event_id: 'event' });
  assert.deepEqual(calendarConflicts([row({ conflict: false, event_id: 'event' }), conflict])
    .map((g) => g.items), [[conflict]]);
  assert.deepEqual(calendarConflicts([]), []);
});
