import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { carePatch, careSaved } = await fixture(`export { carePatch, careSaved } from '@/features/parent/careEdit';`);

const registered = { pickup_guardian_id: 'g1', pickup_name: '김보호' };
const other = { pickup_guardian_id: null, pickup_name: '박이모' };

test('등록 보호자에서 다른 분으로 바꾸면 등록 연결을 풀고 이름과 관계를 함께 보내요', () => {
  assert.deepEqual(carePatch(registered, 'pickup_relation', '이모', '최이모'), { pickup_guardian_id: null, pickup_name: '최이모', pickup_relation: '이모' });
});

test('등록 보호자의 관계만 고쳐도 이름이 비지 않아요', () => {
  assert.deepEqual(carePatch(registered, 'pickup_relation', '외할머니'), { pickup_guardian_id: null, pickup_name: '김보호', pickup_relation: '외할머니' });
});

test('등록 안 된 분에서 다른 분으로 바꾸면 관계도 새로 보내요', () => {
  assert.deepEqual(carePatch(other, 'pickup_relation', '삼촌', '이삼촌'), { pickup_name: '이삼촌', pickup_relation: '삼촌' });
});

test('시간과 투약 칸은 그 칸만 보내고 등록 연결을 건드리지 않아요', () => {
  assert.deepEqual(carePatch(registered, 'pickup_time', '16:30'), { pickup_time: '16:30' });
  assert.deepEqual(carePatch({}, 'medication_dose', '5ml'), { medication_dose: '5ml' });
});

test('서버가 돌려준 값이 보낸 값과 다르면 고쳐진 것으로 보지 않아요', () => {
  const sent = { pickup_guardian_id: null, pickup_name: '최이모', pickup_relation: '이모' };
  assert.equal(careSaved(sent, { ...sent, pickup_time: '16:30' }), true);
  assert.equal(careSaved(sent, { pickup_guardian_id: 'g1', pickup_name: '김보호', pickup_relation: 'mother' }), false);
  assert.equal(careSaved({ pickup_time: '16:30' }, { pickup_time: '16:30:00' }), true);
  assert.equal(careSaved(sent, undefined), false);
});
