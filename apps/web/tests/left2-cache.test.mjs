import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
const hooks=await fixture(`export {useConsultCancel} from '@/api/consult';export {useDecideJoinRequest} from '@/api/account';export {useRuleDecision} from '@/api/memory';export {ApiError} from '@/api/client';`,{
  '@tanstack/react-query':`export const keepPreviousData=x=>x,useQueries=()=>[],useQuery=()=>({});
    export const useMutation=o=>o,useQueryClient=()=>({invalidateQueries:o=>{globalThis.invalidated.push(o.queryKey);}});`,
});
test('[TEST] U72 다른 창에서 취소한 예약과 목록을 충돌 뒤 새로 읽어요',()=>{
  globalThis.invalidated=[];const h=hooks.useConsultCancel('r');
  h.onError?.(new hooks.ApiError(409,'지금 단계에서는 할 수 없는 일이에요.','INVALID_TRANSITION'));
  assert.deepEqual(invalidated,[['request','r'],['consult-requests']]);
});
test('[TEST] U56 연결과 AI 규칙 충돌은 처리 결과를 새로 읽어요',()=>{
  for(const [hook,keys] of [[hooks.useDecideJoinRequest,[['join-requests']]],[hooks.useRuleDecision,[['cards'],['memories']]]]){
    globalThis.invalidated=[];hook().onError?.(new hooks.ApiError(409,'이미 처리했어요'));
    assert.deepEqual(invalidated,keys);
    globalThis.invalidated=[];hook().onError?.(new hooks.ApiError(500,'서버 오류'));assert.deepEqual(invalidated,[]);
  }
});
