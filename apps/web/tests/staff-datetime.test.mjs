import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const staff = await fixture(`export { kstDate, kstDay, kstHm } from '@/api/staff';`, {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => {};',
});

test('[TEST] staff 날짜 공개 함수는 브라우저 TZ와 무관하게 KST 공용 함수를 따른다', () => {
  const tz = process.env.TZ, now = Date.now;
  try {
    Date.now = () => Date.parse('2026-12-31T15:05:00Z');
    for (const zone of ['UTC', 'America/Los_Angeles', 'Asia/Seoul']) {
      process.env.TZ = zone;
      assert.equal(staff.kstDate(), '2027-01-01');
      assert.equal(staff.kstDate(-1), '2026-12-31');
      assert.equal(staff.kstDate(1), '2027-01-02');
      assert.equal(staff.kstDay('2026-12-31T23:30:00'), '2026-12-31');
      assert.equal(staff.kstHm('2026-12-31T23:30:00'), '23:30');
      assert.equal(staff.kstDay('2026-12-31T15:05:00Z'), '2027-01-01');
      assert.equal(staff.kstHm('2026-12-31T15:05:00Z'), '00:05');
    }
  } finally { Date.now = now; if (tz === undefined) delete process.env.TZ; else process.env.TZ = tz; }
});
