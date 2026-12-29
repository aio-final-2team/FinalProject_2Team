import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { newNames } = await fixture(`export { newNames } from '@/v2/live/NoteCorrectSheet';`, {
  '@/api/notes': 'export const useCorrectNote = () => ({});', '@/components/Toast': 'export const useToast = () => () => {};',
  '@/domain/notes': 'export const receivedLabel = () => "";', '@/features/notes/correctionError': 'export const correctionMessage = () => ({});',
  '@/v2/live/OnState': 'export const Fail = () => null;', '@/v2/live/ThreadActions': 'export const Sheet = () => null;',
});

test('[TEST] 정정 글에 새로 적은 다른 아이 이름만 찾아요', () => {
  const kids = ['노을', '김하람', '바다솔'];
  assert.deepEqual(newNames(['산책했어요.'], ['노을이가 울었어요. 바다가 달래 주었어요.'], '바다', kids), ['노을']);
  assert.deepEqual(newNames(['산책했어요.'], ['하람이가 토했어요.'], '바다', kids), ['김하람']);
  assert.deepEqual(newNames(['노을이와 놀았어요.'], ['노을이와 즐겁게 놀았어요.'], '바다', kids), []);
  assert.deepEqual(newNames(['산책했어요.', '노을'], ['바다가 산책했어요!', '노을'], '바다', kids), []);
});
