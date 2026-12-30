import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
const {readInbox,isCardReplyDone}=await fixture(`export {isCardReplyDone} from '@/domain/status'; export {readInbox} from '@/api/cards';`,{
 '@/app/session':`export const useSession=()=>({});`,
 '@/api/stream':`export const useLiveStream=()=>{};`,
 '@/api/client':`export const uuid=()=>''; export const api=url=>{globalThis.__inboxCalls.push(url);return Promise.resolve(globalThis.__inboxResult);};`,
});
test('[TEST] queue는 한 번만 읽고 서버 null/0/items를 그대로 받아요',async()=>{
 const result={items:[{id:'x',teacher_tab:null,home_tab:null,is_closed:false}],total:1,summary:{teacher_now:0}};
 globalThis.__inboxCalls=[];globalThis.__inboxResult=result;
 assert.equal(await readInbox('teacher_now',2,20,'inquiry'),result);
 assert.deepEqual(globalThis.__inboxCalls,['/api/v1/cards?queue=teacher_now&size=20&page=2&request_type=inquiry']);
});
test('[TEST] metadata가 없는 응답도 받은 items를 거르거나 재조회하지 않아요',async()=>{
 const result={items:[{id:'x'}],total:1};globalThis.__inboxCalls=[];globalThis.__inboxResult=result;
 assert.equal(await readInbox('teacher_send'),result);assert.equal(globalThis.__inboxCalls.length,1);
});
test('[TEST] 카드 종료는 상태 이름과 무관하게 서버 is_closed만 따라요',()=>{
 for(const status of ['pending','sent','sent_or_booked','completed','done','approved','rejected']) {
  assert.equal(isCardReplyDone({status}),false,status);
  assert.equal(isCardReplyDone({status,is_closed:false}),false,status);
  assert.equal(isCardReplyDone({status,is_closed:null}),false,status);
  assert.equal(isCardReplyDone({status,is_closed:true}),true,status);
 }
});
