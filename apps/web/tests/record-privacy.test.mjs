import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { commonRecords } = await fixture(`export { commonRecords } from '@/features/records/store';`, {
  '@/api/client': 'export const api = () => {};',
  '@/api/staff': 'export const kstHm = () => {};',
  '@/components/Toast': 'export const useToast = () => {};',
});
test('[TEST] W-17 다른 아이의 기록이나 쉼표 뒤 조각은 추천하지 않는다', () => {
  const items = [{body:'가온이, 땅콩은 먹지 못함'}, {body:'혼자 복약 중'}];
  assert.deepEqual(commonRecords({items}), []);
  assert.deepEqual(commonRecords({items,quick_options:[{key:'help',source:'common',label:'친구 도와줌'}]}), ['친구 도와줌']);
});
