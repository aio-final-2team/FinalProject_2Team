import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const mem = new Map();
globalThis.sessionStorage = {
  getItem: (k) => (mem.has(k) ? mem.get(k) : null),
  setItem: (k, v) => { mem.set(k, String(v)); },
  removeItem: (k) => { mem.delete(k); },
  clear: () => { mem.clear(); },
  key: (i) => [...mem.keys()][i] ?? null,
  get length() { return mem.size; },
};

const { historyKey, readBuddyHistory, writeBuddyHistory, clearBuddyHistory, saveScrollAt, takeScrollAt } = await fixture(
  `export * from '@/v2/parent/buddyHistory';`,
  {},
);

test('[TEST] 대화 저장 후 복원하면 말풍선·조회·보낸 요청·칩 상태가 유지돼요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const key = historyKey('child-a', null);
  assert.match(key, /^yuchion\.v2\.buddy\.parent-1\.child-a\.main$/);

  writeBuddyHistory(key, {
    turns: [
      { id: 2, me: '[TEST] 내일 준비물이 뭐야?' },
      { id: 3, look: { what: 'supplies', from: '2026-12-30', to: '2026-12-30', need: '2026-12-31' }, q: '[TEST] 내일 준비물이 뭐야?', askable: true },
      { id: 4, sent: { id: 'req-1', type: 'inquiry', text: '[TEST] 질문했어요', dates: [] } },
      { id: 5, text: '[TEST] 선생님께 덧붙여 전했어요.' },
    ],
    used: ['supplies'],
    said: ['[TEST] 내일 준비물이 뭐야?'],
    shown: [{ from: '2026-12-30', to: '2026-12-30' }],
  });

  const back = readBuddyHistory(key);
  assert.equal(back.turns.length, 4);
  assert.equal(back.turns[0].me, '[TEST] 내일 준비물이 뭐야?');
  assert.equal(back.turns[1].look.what, 'supplies');
  assert.equal(back.turns[1].restored, true);
  assert.equal(back.turns[2].sent.id, 'req-1');
  assert.equal(back.turns[3].text, '[TEST] 선생님께 덧붙여 전했어요.');
  assert.deepEqual(back.used, ['supplies']);
  assert.deepEqual(back.said, ['[TEST] 내일 준비물이 뭐야?']);
  assert.deepEqual(back.shown, [{ from: '2026-12-30', to: '2026-12-30' }]);
});

test('[TEST] 보내기 전 확인 카드와 직전 안내 말은 저장·복원하지 않아요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const key = historyKey('child-a', null);

  writeBuddyHistory(key, {
    turns: [
      { id: 2, me: '[TEST] 약 먹여 주세요' },
      { id: 3, text: '투약 요청으로 정리했어요.', forDraft: true },
      { id: 4, draft: { kind: 'medication', body: '[TEST] 약 먹여 주세요' } },
    ],
    used: [],
    said: ['[TEST] 약 먹여 주세요'],
    shown: [],
  });

  const back = readBuddyHistory(key);
  assert.deepEqual(back.turns.map((t) => t.id), [2]);
  assert.equal(back.turns.some((t) => t.draft || t.forDraft), false);
});

test('[TEST] 다른 아이와 다른 알림장 날짜는 키가 달라 섞이지 않아요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const kA = historyKey('child-a', null);
  const kB = historyKey('child-b', null);
  const kNote = historyKey('child-a', '2026-12-22');
  assert.notEqual(kA, kB);
  assert.notEqual(kA, kNote);

  writeBuddyHistory(kA, { turns: [{ id: 2, me: '[TEST] 가온 질문' }], used: [], said: [], shown: [] });
  assert.equal(readBuddyHistory(kB).turns.length, 0);
  assert.equal(readBuddyHistory(kNote).turns.length, 0);
});

test('[TEST] 스크롤 위치는 한 번 읽으면 지워지고 로그아웃 접두사로 모두 정리돼요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const key = historyKey('child-a', null);
  writeBuddyHistory(key, { turns: [{ id: 2, me: '[TEST] 질문' }], used: [], said: [], shown: [] });
  saveScrollAt(key, 2, 120);
  assert.deepEqual(takeScrollAt(key), { id: 2, top: 120 });
  assert.equal(takeScrollAt(key), null);

  clearBuddyHistory(key);
  assert.equal(readBuddyHistory(key).turns.length, 0);

  writeBuddyHistory(key, { turns: [{ id: 2, me: '[TEST] 질문' }], used: [], said: [], shown: [] });
  saveScrollAt(key, 2, 80);
  // session.tsx signOut 규칙: yuchion.v2. 접두사 전체 삭제
  for (const k of [...mem.keys()]) if (k.startsWith('yuchion.v2.')) mem.delete(k);
  assert.equal([...mem.keys()].some((k) => k.includes('buddy')), false);
});

test('[TEST] #5: 취소 카드(cancel)와 sendRaw 단추는 저장·복원하지 않아요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const key = historyKey('child-a', null);

  writeBuddyHistory(key, {
    turns: [
      { id: 2, me: '[TEST] 아까 그거 취소해 주세요' },
      { id: 3, cancel: { kind: 'pickup', text: '[TEST] 아까 그거 취소해 주세요', ids: ['req-1'] } },
      { id: 4, text: '이미 취소된 부탁이에요.', sendRaw: '[TEST] 아까 그거 취소해 주세요' },
    ],
    used: [],
    said: ['[TEST] 아까 그거 취소해 주세요'],
    shown: [],
  });

  const back = readBuddyHistory(key);
  assert.deepEqual(back.turns.map((t) => t.id), [2, 4]);
  assert.equal(back.turns.some((t) => t.cancel), false);
  assert.equal(back.turns[1].sendRaw, undefined);
});

test('[TEST] #7: 날짜가 바뀌면 어제 대화·칩·조회 기간이 자동으로 비워지고 같은 날만 남아요', () => {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  const key = historyKey('child-a', null);

  writeBuddyHistory(
    key,
    {
      turns: [{ id: 2, me: '[TEST] 어제 뭐 먹었어?' }],
      used: ['meal'],
      said: ['[TEST] 어제 뭐 먹었어?'],
      shown: [{ from: '2026-12-30', to: '2026-12-30' }],
    },
    '2026-12-30',
  );
  saveScrollAt(key, 2, 100);

  // 같은 날은 그대로 복원돼요.
  const sameDay = readBuddyHistory(key, '2026-12-30');
  assert.equal(sameDay.turns.length, 1);
  assert.deepEqual(sameDay.used, ['meal']);

  // 다음 날이 되면 자동 초기화되고 저장소에서도 지워져요.
  const nextDay = readBuddyHistory(key, '2026-12-31');
  assert.deepEqual(nextDay.turns, []);
  assert.deepEqual(nextDay.used, []);
  assert.deepEqual(nextDay.said, []);
  assert.deepEqual(nextDay.shown, []);
  assert.equal(mem.has(key), false);
  assert.equal(mem.has(`${key}.at`), false);

  // 계정이 바뀌었거나 로그아웃한 뒤에는 앞 계정 키로 다시 저장하지 않아요.
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-2' }));
  writeBuddyHistory(key, { turns: [{ id: 3, me: '[TEST] 늦게 온 답' }], used: [], said: [], shown: [] }, '2026-12-31');
  assert.equal(mem.has(key), false);
});
