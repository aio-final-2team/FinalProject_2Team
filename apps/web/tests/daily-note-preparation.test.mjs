import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

test('알림장 준비물 입력은 계속 제공해요', () => {
  const source = readFileSync('src/v2/live/NotesFlowV2.tsx', 'utf8');
  assert.match(source, /<label htmlFor="note-supplies"[^>]*><h2>준비물<\/h2>/);
  assert.match(source, /id="note-supplies"[^>]*value=\{supplies\} onChange=/);
});
