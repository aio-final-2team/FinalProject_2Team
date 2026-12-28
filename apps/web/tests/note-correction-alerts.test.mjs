import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('같은 글의 두 번째 정정도 알림함에 따로 남아요', async () => {
  const { groupParentAlerts } = await fixture(`export { groupParentAlerts } from '@/v2/parent/alertLines';`);
  const alert = {kind:'note_corrected',title:'알림장이 고쳐졌어요',body:null,child_name:'하늘',request_id:null};
  const rows = groupParentAlerts([{...alert,id:'version-3'}, {...alert,id:'version-2'}]);
  assert.equal(rows.length, 2);
  assert.deepEqual(rows.map((row) => row.n.id), ['version-3', 'version-2']);
});

test('기존 버스 도착 묶음은 유지해요', async () => {
  const { groupParentAlerts } = await fixture(`export { groupParentAlerts } from '@/v2/parent/alertLines';`);
  const rows = groupParentAlerts([{id:'a',kind:'bus_arriving',deliver_after:'2026-12-28T09:00:00+09:00',read_at:null},
    {id:'b',kind:'bus_arriving',deliver_after:'2026-12-28T09:05:00+09:00',read_at:null}]);
  assert.equal(rows.length, 1);
  assert.deepEqual(rows[0].times, ['09:00', '09:05']);
});
