import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { build } from "esbuild";

/* 투약·하원은 보낸 뒤에 완료해도 알림장에 완료로 보인다(12/29 성주). 상태는 서버 request_status만 쓴다 */
const out = await build({ entryPoints: ["src/domain/notes.ts"], bundle: true, write: false, format: "esm", platform: "node", alias: { "@": `${process.cwd()}/src` } });
const { careLineText, careStatusText, careDone, noteSections } = await import(`data:text/javascript;base64,${Buffer.from(out.outputFiles[0].text).toString("base64")}`);
const line = (key, request_status, value = "해열 시럽 3ml, 12:30 투약 요청이 있었어요(아직 투약 완료 표시 전이에요)") => ({ key, value, request_status });

test("완료하면 상태가 완료로 바뀌고 '아직 완료 전' 글은 빠져요", () => {
  assert.equal(careStatusText(line("medication", "completed")), "투약 완료");
  assert.equal(careStatusText(line("pickup", "completed")), "인계 완료");
  assert.equal(careLineText(line("medication", "completed")), "해열 시럽 3ml, 12:30");
  assert.equal(careLineText(line("pickup", "completed", "최이모(이모) 오후 5시 인계 요청이 있었어요 — 정문에서 만났어요")), "최이모(이모) 오후 5시 — 정문에서 만났어요");
  /* 보호자가 쓴 원문은 건드리지 않는다 */
  assert.equal(careLineText(line("pickup", "assigned", "오늘 할머니가 데리러 가요")), "오늘 할머니가 데리러 가요");
});

test("완료하지 않았으면 결론은 '완료 전' 하나이고, 확인·접수 단계는 적지 않아요", () => {
  for (const s of ["received", "assigned", "on_hold"]) assert.equal(careStatusText(line("medication", s)), "완료 전");
  assert.equal(careStatusText(line("medication", "rejected")), "처리 안 함");
});

test("상태를 못 받았으면 보낸 글을 그대로 보여요", () => {
  assert.equal(careStatusText(line("medication", null)), null);
  assert.match(careLineText(line("medication", null)), /아직 투약 완료 표시 전이에요/);
});

test("투약·하원 줄은 한 묶음이고 다른 줄의 순서는 그대로예요", () => {
  const keys = noteSections(["day", "medication", "medication", "pickup", "supplies"].map((k) => line(k))).map((g) => g.map((l) => l.key));
  assert.deepEqual(keys, [["day"], ["medication", "medication", "pickup"], ["supplies"]]);
});

test("보호자와 선생님 알림장이 같은 줄을 써요", () => {
  for (const f of ["src/v2/parent/NoteV2.tsx", "src/v2/live/SentNotesV2.tsx"]) assert.match(readFileSync(f, "utf8"), /<CareLines items=\{lines\} \/>/);
});

test('[TEST] 한 줄에 묶인 요청 모두의 현재 상태를 세고, 일부 완료를 전체 완료로 보이지 않아요', () => {
  const grouped = { ...line('medication', 'received'), request_statuses: { a: 'received', b: 'assigned', c: 'completed' } };
  assert.equal(careStatusText(grouped), '완료 전 2건 · 투약 완료 1건');
  assert.equal(careDone(grouped), false);
  assert.equal(careDone({ ...grouped, request_statuses: { a: 'completed', b: 'completed', c: 'completed' } }), true);
  assert.equal(careStatusText({ ...grouped, request_statuses: { a: 'completed', b: 'completed', c: 'completed' } }), '투약 완료 3건');
});
