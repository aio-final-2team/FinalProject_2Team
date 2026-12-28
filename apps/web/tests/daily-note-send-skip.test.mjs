import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('일반 발송은 제외 목록 없이 보내고 제외 발송만 선택 목록을 넘겨요', () => {
  const source = readFileSync('src/v2/live/NotesFlowV2.tsx', 'utf8');
  assert.match(source, /mutationFn: async \(skipChildIds: string\[\]\) =>[\s\S]*?skip_child_ids: skipChildIds/);
  assert.match(source, /onClick=\{\(\) => send\.mutate\(\[\]\)\}/);
  assert.match(source, /onClick=\{\(\) => send\.mutate\(skipChildIds\)\}/);
  assert.match(source, /\{skipChildIds\.length\}명 빼고 보내기/);
});
