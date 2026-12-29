import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fixture } from './render.mjs';
const { fitDocument, DOC_FILE_RE, DOC_FILE_TYPES, MAX_DOC_BYTES: MAX } = await fixture(`export { fitDocument, DOC_FILE_RE, DOC_FILE_TYPES, MAX_DOC_BYTES } from '@/api/documents';`);
let source, attempts, released;
beforeEach(() => {
  source = { w: 4032, h: 3024, bytes: () => 100 }; attempts = []; released = 0;
  URL.createObjectURL = () => 'blob:test'; URL.revokeObjectURL = () => { released++; };
  globalThis.Image = class {
    get naturalWidth() { return source.w; } get naturalHeight() { return source.h; }
    async decode() { if (source.broken) throw Error('[TEST] decode'); }
  };
  globalThis.document = { createElement: () => ({ getContext: () => ({ fillRect() {}, drawImage() {} }),
    toBlob(done, type, quality) { attempts.push([this.width, this.height, type, quality]); done(new Blob([new Uint8Array(source.bytes(quality))], { type })); } }) };
});
test('[TEST] jpg/jpeg/png/webp 고르기와 모바일 MIME을 두 업로드 창이 같이 써요', () => {
  for (const ext of ['JPG', 'jpeg', 'png', 'webp', 'pdf', 'hwpx', 'hwp', 'docx', 'txt', 'md']) assert.ok(DOC_FILE_RE.test(`서류.${ext}`));
  assert.ok(!DOC_FILE_RE.test('서류.gif'));
  for (const type of ['image/jpeg', 'image/png', 'image/webp']) assert.ok(DOC_FILE_TYPES.split(',').includes(type));
  for (const path of ['src/features/teacher/UploadSheet.tsx', 'src/v2/live/DocUploadSheet.tsx']) {
    const text = readFileSync(path, 'utf8');
    assert.match(text, /accept=\{DOC_FILE_TYPES\}/); assert.match(text, /await fitDocument\(f\)/); assert.ok(!text.includes('capture='));
  }
});
test('[TEST] 2MiB보다 큰 서류도 2400 JPEG95로 줄인 다음 올려요', async () => {
  const file = new File([new Uint8Array(MAX + 1)], '안내문.png', { type: 'image/png' });
  const result = await fitDocument(file);
  assert.equal(result.name, '안내문.jpg'); assert.equal(result.type, 'image/jpeg'); assert.ok(result.size <= MAX);
  assert.deepEqual(attempts, [[2400, 1800, 'image/jpeg', .95]]); assert.equal(released, 1);
});
test('[TEST] 긴 변을 그대로 두고 JPEG95→85→75에서 필요한 만큼만 다시 저장해요', async () => {
  for (const quality of [.85, .75]) {
    attempts = []; source.bytes = (q) => q <= quality ? MAX : MAX + 1;
    assert.equal((await fitDocument(new File(['x'], 'a.jpg'))).size, MAX);
    assert.deepEqual(attempts.map(a => a[3]), quality === .85 ? [.95, .85] : [.95, .85, .75]);
    assert.ok(attempts.every(a => a[0] === 2400 && a[1] === 1800));
  }
});
test('[TEST] 작은 서류는 키우지 않고, 끝내 못 줄이거나 디코딩 실패면 서류 안내를 보여요', async () => {
  source.w = 40; source.h = 80;
  await fitDocument(new File(['x'], 'a.jpg')); assert.deepEqual(attempts[0].slice(0, 2), [40, 80]);
  source.bytes = () => MAX + 1;
  await assert.rejects(fitDocument(new File(['x'], 'a.jpg')), /서류를 2MB 이하로 줄이지 못했어요/);
  source.broken = true;
  await assert.rejects(fitDocument(new File(['x'], 'a.jpg')), /서류를/);
});
