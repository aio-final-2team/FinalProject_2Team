import test from 'node:test';
import assert from 'node:assert/strict';
import {fixture} from './render.mjs';
const {actualTimeLabel,needsBusCheck,busCheckWarning}=await fixture(`
export {actualTimeLabel} from '@/features/care/actualTime';
export {needsBusCheck,busCheckWarning} from '@/domain/wording';
`);
test('[TEST] 어제 투약은 날짜와 시각을 함께, 날짜 없는 옛 기록은 미기록으로 보여요',()=>{
 assert.equal(actualTimeLabel({actual_time:'12:40',actual_at:'2026-12-29T12:40:00+09:00'},'2026-12-30'),'12월 29일 12:40');
 assert.equal(actualTimeLabel({actual_time:'12:40',actual_at:'2026-12-30T12:40:00+09:00'},'2026-12-30'),'12:40');
 assert.match(actualTimeLabel({actual_time:'12:40'},'2026-12-30'),/날짜 미기록/);
});
test('[TEST] 배정된 버스도 자동으로 읽었으면 사람 확인을 생략하지 않아요',()=>{
 const c={type:'pickup',pickup_method:'bus',bus_assigned:true,bus_unconfirmed:true};
 assert.equal(needsBusCheck(c),true);assert.match(busCheckWarning(c),/보호자에게/);
 assert.equal(needsBusCheck({...c,bus_unconfirmed:false}),false);
});
