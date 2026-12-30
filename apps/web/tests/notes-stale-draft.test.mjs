import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const notesFlow = readFileSync('src/v2/live/NotesFlowV2.tsx', 'utf8');
const session = readFileSync('src/app/session.tsx', 'utf8');

test('지워진 초안 404는 저장된 입력 ID를 비우고 자료 단계로 돌아가요', () => {
  assert.match(notesFlow, /job\.error instanceof ApiError && job\.error\.status === 404/);
  assert.match(notesFlow, /clearInputId\(cls, today\)/);
  assert.match(notesFlow, /sessionStorage\.removeItem\(pendingDraftKey\(cls, today\)\)/);
  assert.match(notesFlow, /onDraftGone=\{\(\) => \{ setJob\(null\); setStep\("source"\)/);
});

test('준비물과 활동 선택 저장 키는 반 id와 날짜를 함께 써요', () => {
  assert.match(notesFlow, /SUP_KEY = \(cls: string, d: string\) => `yuchion\.v2\.noteSup\.\$\{cls\}\.\$\{d\}`/);
  assert.match(notesFlow, /PICK_KEY = \(cls: string, d: string\) => `yuchion\.v2\.notePick\.\$\{cls\}\.\$\{d\}`/);
  assert.doesNotMatch(notesFlow, /yuchion\.v2\.noteSup\.\$\{d\}/);
  assert.doesNotMatch(notesFlow, /yuchion\.v2\.notePick\.\$\{d\}/);
});

test('로그아웃하면 알림장 임시 저장값도 지워요', () => {
  assert.match(session, /k\.startsWith\("yuchion\.input\."\)/);
  assert.match(session, /k\.startsWith\("yuchion\.plainOk\."\)/);
  assert.match(session, /k\.startsWith\("yuchion\.v2\."\)/);
});
