import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { pickupCheck, pickupCheckShort } = await fixture(`export { pickupCheck, pickupCheckShort } from '@/domain/wording';`);

test('오는 분을 안 적은 하원은 모르는 분이 온다고 말하지 않아요', () => {
  for (const who of [{}, { pickup_name: null, pickup_relation: null }, { pickup_name: ' ', pickup_relation: '' }]) {
    assert.equal(pickupCheck(who), '데리러 오는 분이 적혀 있지 않아요. 보호자께 확인해 주세요.');
    assert.equal(pickupCheckShort(who), '오는 분 안 적힘');
  }
});
test('관계만 적혔으면 이름이 없다고 말해요', () => {
  assert.equal(pickupCheck({ pickup_name: null, pickup_relation: '할머니' }), '데리러 오는 분의 이름이 적혀 있지 않아요. 보호자께 확인해 주세요.');
});
test('이름이 있으면 등록되지 않은 분이라고 말해요', () => {
  assert.equal(pickupCheck({ pickup_name: '김미영', pickup_relation: '이모' }), '등록되지 않은 분이 데리러 와요. 보호자께 먼저 확인해 주세요.');
  assert.equal(pickupCheckShort({ pickup_name: '김미영' }), '등록 안 된 분');
});
