import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
const {careDay,careByDay,careToCheck}=await fixture(`export {careDay,careByDay,careToCheck} from '@/api/care';`);
const c={id:'unknown',type:'pickup',status:'received',date_unclear:true,care_date:'2026-12-30',created_at:'2026-12-30T03:00:00Z'};
test('[TEST] 2-D 날 모름은 오늘·지난 날·다음 날 분류 대신 날짜 확인으로 모아요',()=>{
  assert.equal(careDay(c),'');
  const groups=careByDay([c],'2026-12-30');
  assert.deepEqual(groups.now,[]); assert.deepEqual(groups.past,[]); assert.deepEqual(groups.next,[]);
  assert.deepEqual(groups.unknown,[c]); assert.equal(careToCheck(c,'2026-12-30'),false);
});
