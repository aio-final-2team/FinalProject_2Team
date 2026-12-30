import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { BusV2 } = await fixture(`export { BusV2 } from '@/v2/live/BusV2';`, {
  react: `export const useState = v => globalThis.hooks.state(v); export const useRef = v => ({current:v}); export const useEffect = () => {};`,
  '@tanstack/react-query': `export const useQuery = () => globalThis.routes; export const useQueryClient = () => globalThis.qc;`,
  '@/api/client': 'export class ApiError extends Error {} export const api = async () => ({});',
  '@/v2/live/OnState': 'export const OnLine = () => null; export const OnState = () => null; export const LoadFail = () => null; export const Fail = () => null;',
  '@/v2/live/ThreadActions': 'export const Sheet = () => null;',
});
const nodes = n => !n || typeof n !== 'object' ? [] : Array.isArray(n) ? n.flatMap(nodes) : [n, ...nodes(n.props?.children)];
function draw(run) {
  globalThis.localStorage = {removeItem:()=>{},setItem:()=>{},getItem:()=>null};
  let i = 0; const values = [run,null,null,'outbound',false,'옛 중복 경고'];
  globalThis.hooks = {state: v => {const k=i++; return [k < values.length ? values[k] : v, x => values[k]=x];}};
  return {tree: BusV2(),values};
}
test('[TEST] 종료 때 서버 목록과 경고도 비워 옛 운행이 돌아오지 않아요', () => {
  const run = {id:'run',route_id:'route',direction:'inbound'};
  globalThis.routes = {data:{items:[{id:'route',name:'노선',stops:[],running:{...run,mine:true}}]}};
  globalThis.qc = {setQueryData: (_, f) => routes.data=f(routes.data), invalidateQueries: () => {}};
  const {tree,values} = draw(run);
  nodes(tree).find(n => n.props?.onEnd).props.onEnd(run,false);
  assert.equal(routes.data.items[0].running,null);
  assert.equal(values[5],'');
});
test('[TEST] 다른 담임의 등원 운행에는 등원 방향만 선택돼요', () => {
  globalThis.routes = {data:{items:[{id:'route',name:'노선',stops:[],running:{id:'run',direction:'inbound',started_at:'2026-12-30T00:00:00Z'}}]}};
  const {tree} = draw(null);
  const inbound = nodes(tree).find(n => n.props?.role === 'radio' && n.props.children === '등원');
  assert.equal(inbound.props['aria-checked'],true);
  assert.equal(inbound.props.disabled,true);
});
