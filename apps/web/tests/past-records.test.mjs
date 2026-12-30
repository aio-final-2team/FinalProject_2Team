import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { prevDay, recordDateLabel, groupPastRecords } = await fixture(`export * from '@/v2/live/pastRecords';`);

test('[TEST] prevDay는 달과 해가 바뀌는 경계를 정확히 계산해요', () => {
  assert.equal(prevDay('2026-12-30'), '2026-12-29');
  assert.equal(prevDay('2027-01-01'), '2026-12-31');
  assert.equal(prevDay('2026-03-01'), '2026-02-28');
});

test('[TEST] recordDateLabel은 어제·같은 해·다른 해를 분명하게 보여 줘요', () => {
  assert.equal(recordDateLabel('2026-12-29', '2026-12-30'), '어제 · 12월 29일 (화)');
  assert.equal(recordDateLabel('2026-12-23', '2026-12-30'), '12월 23일 (수)');
  assert.equal(recordDateLabel('2025-12-31', '2026-12-30'), '2025년 12월 31일 (수)');
  assert.equal(recordDateLabel('2026-12-31', '2027-01-01'), '어제 · 2026년 12월 31일 (목)');
});

test('[TEST] groupPastRecords는 오늘 기록을 빼고 중복을 없애 날짜 내림차순·같은 날 시간순으로 묶어요', () => {
  const items = [
    { id: 't1', child_id: 'c1', body: '[TEST] 오늘', note_date: '2026-12-30', created_at: '2026-12-30T01:00:00Z' },
    { id: 'f1', child_id: 'c1', body: '[TEST] 미래', note_date: '2026-12-31', created_at: '2026-12-31T01:00:00Z' },
    { id: 'o1', child_id: 'c1', body: '[TEST] 옛 기록', note_date: '2026-12-23', created_at: '2026-12-23T02:00:00Z' },
    { id: 'y2', child_id: 'c1', body: '[TEST] 어제 나중', note_date: '2026-12-29', created_at: '2026-12-29T03:00:00Z' },
    { id: 'y1', child_id: 'c1', body: '[TEST] 어제 먼저', note_date: '2026-12-29', created_at: '2026-12-29T01:00:00Z' },
    { id: 'y1', child_id: 'c1', body: '[TEST] 어제 중복', note_date: '2026-12-29', created_at: '2026-12-29T01:00:00Z' },
  ];
  const groups = groupPastRecords(items, '2026-12-30');
  assert.deepEqual(
    groups.map((g) => ({ date: g.date, label: g.label, ids: g.items.map((r) => r.id) })),
    [
      { date: '2026-12-29', label: '어제 · 12월 29일 (화)', ids: ['y1', 'y2'] },
      { date: '2026-12-23', label: '12월 23일 (수)', ids: ['o1'] },
    ],
  );
  assert.equal(groups[0].items[0].body, '[TEST] 어제 먼저');
});
