import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { useCareAct } = await fixture(`export { useCareAct } from '@/v2/live/CareV2';`, {
  'react': `export * from 'react'; export const useState = () => ['', () => {}]; export const useRef = value => ({current:value});`,
  '@/api/care': `export const useCareDecision = () => ({isPending:false, mutate: (args, callbacks) => globalThis.careCalls.push({args, callbacks})});
    export const CHECK_LABEL={}, MISSING_LABEL={}, SAID_LABEL='', careDay=()=>'', careSaid=()=>null, careSaidShort=()=>'', careWas=()=>'', useCareRequests=()=>({});`,
  '@/v2/live/media': 'export const Face=()=>null, useClassId=()=>null, useKidPhotos=()=>({});',
  '@/v2/live/InboxV2': 'export const Empty=()=>null;',
  '@/v2/live/OnState': 'export const Fail=()=>null, LoadFail=()=>null;',
  '@/components/Toast': 'export const useToast = () => () => {};',
});

test('[TEST] 되돌리기 연타는 첫 요청이 끝날 때까지 한 번만 보내요', () => {
  globalThis.careCalls = [];
  const { act } = useCareAct();
  const care = {id:'one', type:'medication', version:1};
  const callbacks = {done:()=>{}, stale:()=>{}};
  act(care, 'undo', '잘못 눌렀어요', callbacks);
  act(care, 'undo', '잘못 눌렀어요', callbacks);
  assert.equal(globalThis.careCalls.length, 1);
  globalThis.careCalls[0].callbacks.onSettled();
  act(care, 'undo', '다시 확인했어요', callbacks);
  assert.equal(globalThis.careCalls.length, 2);
});
