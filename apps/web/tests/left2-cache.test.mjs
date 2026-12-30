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
