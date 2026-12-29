import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { failureLine } = await fixture(`export { failureLine } from '@/features/face/failure';`);
const face = await fixture(`export { readCamera, saveCamera } from '@/features/face/failure';`);
const cap = await fixture(`export { ringPoint, directionName, guideBin } from '@/features/face/capture';`);

test('이유마다 보호자가 바로 할 행동을 말해요', () => {
  assert.equal(failureLine('few', 12, 30), '30장 중 12장만 얼굴이 또렷하게 찍혔어요. 밝은 곳에서 아이 얼굴이 크게 나오게 다시 찍어 주세요');
  assert.match(failureLine('directions', 30, 30), /별을 따라 천천히, 더 크게 돌려서 다시 찍어 주세요$/);
  assert.equal(failureLine('mismatch', 30, 30), '등록해 둔 얼굴과 달라 보여요. 아이 얼굴만 나오게 다시 찍어 주세요');
  assert.equal(failureLine('error', 0, 30), '등록을 마치지 못했어요. 잠시 뒤 다시 시도해 주세요');
});

test('다른 사람으로 보인 경우에 밝은 곳에서 다시라고 틀리게 말하지 않아요', () => {
  assert.ok(!failureLine('mismatch', 30, 30).includes('밝은 곳'));
  assert.ok(!failureLine('error', 0, 30).includes('밝은 곳'));
});

test('이유를 모르는 옛 응답은 지금 문구 그대로예요', () => {
  assert.equal(failureLine(undefined, 0, 30), '얼굴이 잘 안 보인 사진이 많아요. 밝은 곳에서 다시 찍어 주세요');
});

test('모자란 방향은 앞 카메라에서 고개를 돌리라고 말해요', () => {
  assert.equal(failureLine('directions', 30, 30, ['left'], false), '왼쪽으로 돌린 얼굴이 모자라요. 고개를 왼쪽으로 돌려서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['right'], false), '오른쪽으로 돌린 얼굴이 모자라요. 고개를 오른쪽으로 돌려서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['up'], false), '위를 본 얼굴이 모자라요. 고개를 위로 들어서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['down'], false), '아래를 본 얼굴이 모자라요. 고개를 아래로 숙여서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 0, 30, ['front'], false), '정면 얼굴이 모자라요. 화면을 똑바로 보고 다시 찍어 주세요');
});

test('뒤 카메라는 폰을 옮기라고 말하고 위·아래가 서로 바뀌어요', () => {
  assert.equal(failureLine('directions', 30, 30, ['left'], true), '왼쪽 방향 얼굴이 모자라요. 폰을 왼쪽으로 옮겨서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['up'], true), '아래 방향 얼굴이 모자라요. 폰을 아래로 옮겨서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['down'], true), '위 방향 얼굴이 모자라요. 폰을 위로 옮겨서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 0, 30, ['front'], true), '정면 얼굴이 모자라요. 아이 얼굴이 정면으로 보이게 폰을 들고 다시 찍어 주세요');
});

test('여러 방향이 비어도 두 개까지만 말해요', () => {
  assert.equal(failureLine('directions', 30, 30, ['right', 'up', 'left'], false), '오른쪽·위 방향 얼굴이 모자라요. 별을 따라 고개를 그쪽으로 돌려서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['left', 'down'], true), '왼쪽·위 방향 얼굴이 모자라요. 별을 따라 폰을 그쪽으로 옮겨서 다시 찍어 주세요');
});

test('방향을 모르는 directions는 크게 돌리라고만 말해요', () => {
  assert.match(failureLine('directions', 30, 30, [], false), /더 크게 돌려서 다시 찍어 주세요$/);
  assert.match(failureLine('directions', 30, 30), /더 크게 돌려서 다시 찍어 주세요$/);
});

test('말하는 방향이 화면 게이지에서 별이 그려지는 쪽과 같아요', () => {
  const at = (bin, rear) => cap.ringPoint(bin * Math.PI / 6, 97, rear);
  // 앞 카메라: 거울 화면이라 게이지의 왼쪽 칸(6번)은 화면 왼쪽이고 이름도 "왼쪽"이다
  assert.ok(at(6, false).x < 160 && cap.directionName(cap.guideBin(6, false)) === '왼쪽');
  assert.ok(at(0, false).x > 160 && cap.directionName(cap.guideBin(0, false)) === '오른쪽');
  assert.ok(at(3, false).y < 160 && cap.directionName(cap.guideBin(3, false)) === '위');
  assert.ok(at(9, false).y > 160 && cap.directionName(cap.guideBin(9, false)) === '아래');
  // 뒤 카메라: 세로만 뒤집혀 그려지고, 말하는 이름도 위·아래가 바뀐다
  assert.ok(at(3, true).y > 160 && cap.directionName(cap.guideBin(3, true)) === '아래');
  assert.ok(at(9, true).y < 160 && cap.directionName(cap.guideBin(9, true)) === '위');
  assert.ok(at(6, true).x < 160 && cap.directionName(cap.guideBin(6, true)) === '왼쪽');
});

test('어느 카메라로 찍었는지 모르면 위·아래를 한쪽으로 단정하지 않아요', () => {
  assert.equal(failureLine('directions', 30, 30, ['up'], null), '위쪽이나 아래쪽 얼굴이 모자라요. 위아래로 더 크게 움직여서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['down']), '위쪽이나 아래쪽 얼굴이 모자라요. 위아래로 더 크게 움직여서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['left']), '왼쪽 방향 얼굴이 모자라요. 별을 따라 왼쪽으로 더 크게 움직여서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['right', 'up']), '오른쪽·위아래 방향 얼굴이 모자라요. 별을 따라 그쪽으로 더 크게 움직여서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['up', 'down']), '위쪽이나 아래쪽 얼굴이 모자라요. 위아래로 더 크게 움직여서 다시 찍어 주세요');
});

test('마지막에 쓴 카메라를 아이별로 적어 두고, 화면을 다시 열어도 위·아래 안내가 맞아요', () => {
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  assert.equal(face.readCamera('kid-a', store), null); // 아직 모름
  face.saveCamera('kid-a', true, store);
  face.saveCamera('kid-b', false, store);
  assert.equal(face.readCamera('kid-a', store), true); // 뒤 카메라
  assert.equal(face.readCamera('kid-b', store), false); // 아이마다 따로
  // 뒤 카메라로 찍고 화면을 다시 연 경우: 서버의 up은 폰을 아래로 옮기라는 말이에요
  assert.equal(failureLine('directions', 30, 30, ['up'], face.readCamera('kid-a', store)), '아래 방향 얼굴이 모자라요. 폰을 아래로 옮겨서 다시 찍어 주세요');
  assert.equal(failureLine('directions', 30, 30, ['up'], face.readCamera('kid-b', store)), '위를 본 얼굴이 모자라요. 고개를 위로 들어서 다시 찍어 주세요');
  // 저장소가 막혀 있어도 죽지 않는다
  const broken = { getItem() { throw new Error('x'); }, setItem() { throw new Error('x'); } };
  face.saveCamera('kid-a', true, broken);
  assert.equal(face.readCamera('kid-a', broken), null);
});

test('[TEST] W-27 오류 문구와 관계없이 브라우저의 권한 거부만 안내한다', async () => {
  const { cameraFailure } = await fixture(`export { cameraFailure } from '@/features/face/failure';`);
  assert.ok(cameraFailure(new DOMException('카메라 접근이 차단됐어요', 'NotAllowedError')).denied);
  assert.ok(!cameraFailure(new DOMException('허용된 카메라가 없어요', 'NotFoundError')).denied);
});
