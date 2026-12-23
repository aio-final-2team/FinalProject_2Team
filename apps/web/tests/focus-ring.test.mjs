import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/* 학부모 화면의 글 칸(.field)은 바깥 칸이 포커스 테두리를 그린다. 안쪽 입력칸에 공통 테두리가 한 겹 더 생기면 두 겹으로 보인다.
   공통 규칙이 :is()로 특이도를 높이면 아래의 ".field 안은 테두리 없음" 규칙을 이겨 버리므로 :where()로 낮춰 둬야 한다. */
const css = readFileSync('src/v2/parent/pv2.css', 'utf8');
const rule = (needle) => css.split('\n').find((line) => line.includes(needle)) ?? '';

test('공통 포커스 테두리는 .field 안의 입력칸 규칙을 이기지 못해요', () => {
  const common = rule('textarea,select):focus-visible{outline:2px');
  assert.ok(common, '공통 포커스 규칙이 있어야 해요');
  assert.match(common, /^\.pv2 :where\(/);
  assert.match(rule('.pv2 .field :is(input,textarea):focus-visible'), /outline:0/);
});
