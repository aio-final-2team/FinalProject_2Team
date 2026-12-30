import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { fixture } from './render.mjs';
const { render } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { BusCard } from '@/v2/parent/BusLine';
  export const render = b => renderToStaticMarkup(<BusCard b={b}/>);
`, {
  '@/v2/parent/BState': 'export const BState = ({children}) => <div>{children}</div>;',
  '@/api/client': 'export const api = () => {};',
  '@/v2/parent/data': 'export const hm = () => ""; export const ro = () => "로"; export const useBus = () => ({}); export const useChild = () => ({});',
  '@/v2/parent/ParentV2Layout': 'export const Ic = {}; export const BackTop = () => null;',
});
test('[TEST] 좌표 없는 운행은 아직 받지 못했다고 보여요', () => {
  assert.match(render({progress:null, stops:[{name:'우리',mine:true}],status:'running'}), /아직 버스 위치가 없어요/);
});
test('[TEST] 종료 요청 실패는 서버의 10분 자동 종료와 모순되지 않아요', () => {
  const s = readFileSync('src/v2/live/BusV2.tsx','utf8');
  assert.doesNotMatch(s, /자동으로 끝나지 않아요/);
  assert.match(s, /10분 동안 위치가 오지 않으면 자동으로 끝나요/);
});
