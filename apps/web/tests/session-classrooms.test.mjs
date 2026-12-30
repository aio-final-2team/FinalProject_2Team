import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { SessionProvider }=await fixture(`export {SessionProvider} from '@/app/session';`,{
 react:'export const createContext=()=>({Provider:()=>null}); export const useContext=()=>({}); export const useState=v=>[typeof v==="function"?v():v,globalThis.keep]; export const useEffect=f=>globalThis.effects.push(f);',
 '@tanstack/react-query':'export const useQuery=o=>(globalThis.config=o,{data:globalThis.latest}); export const useQueryClient=()=>({clear:()=>globalThis.cleared++});',
 '@/api/client':'export const api=()=>{}; export const getRefresh=()=>null; export const refreshSession=()=>{}; export const serverUp=()=>{}; export const setRefresh=()=>{}; export const setToken=()=>{};',
 '@/api/account':'export const switchMembership=()=>{};',
 '@/app/push':'export const dropPush=()=>{};',
 '@/components/RestoreFailed':'export const RestoreFailed=()=>null;',
});
test('[TEST] 열린 담임 화면은 최신 배정과 저장 정보·캐시를 함께 바꿔요',()=>{
 const old={id:'teacher',role:'teacher',classroom_ids:['old']};
 const m=new Map([['yuchion.user',JSON.stringify(old)]]);
 globalThis.sessionStorage={getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v)};
 globalThis.localStorage={removeItem:()=>{}};globalThis.window=new EventTarget();
 globalThis.effects=[];globalThis.cleared=0;globalThis.config=null;globalThis.keep=()=>{};
 globalThis.latest={user:{...old,classroom_ids:['new'],classrooms:[{id:'new',name:'새 반'}]}};
 SessionProvider({children:null});
 assert.equal(config.refetchInterval,15_000);
 for(const f of effects) f();
 assert.equal(JSON.parse(m.get('yuchion.user')).classroom_ids[0],'new');
 assert.equal(cleared,1);
});
