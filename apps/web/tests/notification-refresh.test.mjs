import assert from 'node:assert/strict';
import test from 'node:test';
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
