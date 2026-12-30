import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
const {legacyRows,readInbox,isCardReplyDone}=await fixture(`export {isCardReplyDone} from "@/domain/status"; export {legacyRows,readInbox} from '@/api/inboxCompat';`,{
 '@/api/client':`export const api=url=>{globalThis.__compatCalls.push(url);return Promise.resolve(globalThis.__compatReply(url));};`,
});
const base=(id,more={})=>({id,kind:'reply_draft',request_id:id,request_type:'inquiry',title:'[TEST]',status:'pending',is_urgent:false,...more});
test('[TEST] 새 칸 null은 서버의 숨김이며 old fallback이 덮지 않아요',()=>{
 const [r]=legacyRows({needs_review:[base('x',{teacher_tab:null,home_tab:null})]},[{allowed_actions:['create_followup'],target:{source_kind:'request',source_id:'x',card_id:null}}]);
 assert.equal(r.teacher_tab,null);assert.equal(r.home_tab,null);
});
test('[TEST] 옛 응답은 상담 종류 전체의 허용 리뷰를 ask로, reply만 send로 복원해요',()=>{
 const groups={needs_review:[base('reply'),base('slots',{kind:'consult_slots',request_type:'consultation'}),base('rule',{kind:'rule_proposal',request_type:null}),base('notes',{kind:'daily_note'})]};
 const rows=legacyRows(groups,[{allowed_actions:['confirm'],target:{source_kind:'request',source_id:'slots',card_id:'slots'}}]);
 assert.deepEqual(rows.map(r=>[r.id,r.home_tab]),[['reply','send'],['slots','ask'],['rule',null],['notes',null]]);
});
test('[TEST] modern metadata/null은 단일 읽기와 원래값을 유지하고 filter도 보내요',async()=>{
 globalThis.__compatCalls=[];const result={items:[base('x',{teacher_tab:null,home_tab:null})],total:1,page:1,size:100,counts:{},type_counts:{},summary:null};
 globalThis.__compatReply=()=>result;
 assert.equal(await readInbox('teacher_now'),result);assert.equal(globalThis.__compatCalls.length,1);assert.match(globalThis.__compatCalls[0],/filter=needs_review&queue=teacher_now/);
});
test('[TEST] queue를 모르는 옛 서버에서도 목록과 숫자가 남아요',async()=>{
 globalThis.__compatCalls=[];
 globalThis.__compatReply=url=>({items:url.includes('filter=needs_review')?[base('reply')]:url.includes('filter=uncertain')?[base('judge')]:[],total:url.includes('filter=needs_review')||url.includes('filter=uncertain')?1:0,page:1,size:100,counts:{}});
 const result=await readInbox('teacher_now');assert.equal(result.total,2);assert.equal(result.summary.teacher_now,2);assert.equal(result.items.length,2);
});

test('[TEST] 옛 보냄 상태는 입력을 잠그고 서버 false/null은 뒤집지 않아요',()=>{
 for(const status of ['sent','sent_or_booked','completed','done','approved','rejected']) {
  assert.equal(isCardReplyDone({status}),true,status);
  assert.equal(isCardReplyDone({status,is_closed:false}),false,status);
  assert.equal(isCardReplyDone({status,is_closed:null}),false,status);
 }
 assert.equal(isCardReplyDone({status:'pending'}),false);
 assert.equal(isCardReplyDone({status:'pending',is_closed:true}),true);
});
