import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { fixture } from './render.mjs';
const { useNotifications }=await fixture(`export {useNotifications} from '@/api/notifications';`,{
 '@tanstack/react-query':'export const useQuery=o=>o; export const useMutation=()=>({}); export const useQueryClient=()=>({});',
 '@/api/client':'export const api=()=>{};',
});
test('[TEST] 방금 읽은 알림도 재진입·창 복귀 때 새로 읽어요',()=>{
 const q=useNotifications();
 assert.equal(q.refetchOnMount,'always');
 assert.equal(q.refetchOnWindowFocus,'always');
});

test("[TEST] 읽지 않은 점 크기를 알림 줄 전체에 적용하지 않아요",()=>{
 const css=readFileSync("src/v2/parent/pv2.css","utf8");
 assert.equal(css.includes(".pv2 .unread{flex:none;width:8px"),false);
 assert.equal(css.includes(".pv2 span.unread{flex:none;width:8px"),true);
});
