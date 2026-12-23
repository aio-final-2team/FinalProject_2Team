import assert from "node:assert/strict";
import { existsSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

/* 시안에 적힌 이름·반·숫자가 실제로 열리는 새 화면에 남으면, 어느 선생님이 들어가도 남의 반 이름과 틀린 숫자를 본다.
   앱 주소(router.tsx)에서 이어지는 v2 파일만 본다. 시안 그대로인 파일은 앱 주소에 이어질 때부터 검사한다. */
const src = join(dirname(fileURLToPath(import.meta.url)), "../src");
const read = (f) => readFileSync(f, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "$1");
const find = (from, name) => {
  const base = name.startsWith("@/") ? join(src, name.slice(2)) : name.startsWith(".") ? resolve(dirname(from), name) : null;
  return base && ["", ".tsx", ".ts"].map((e) => base + e).find((f) => existsSync(f) && statSync(f).isFile());
};

const opened = new Set(), screens = [];
const visit = (f) => {
  if (!f || opened.has(f) || !/\.tsx?$/.test(f)) return;
  opened.add(f);
  const code = read(f);
  for (const m of code.matchAll(/(?:from|import)\s*\(?\s*"([^"]+)"/g)) visit(find(f, m[1]));
  for (const m of code.matchAll(/<V2Screen name="(\w+)"/g)) { const s = join(src, `v2/screens/${m[1]}.tsx`); screens.push(s); visit(s); }
};
visit(join(src, "app/router.tsx"));
const v2 = [...opened].filter((f) => f.includes("/v2/"));

const SAMPLE = /(?<![가-힣])(이수진|김하늘|하늘이|서준|지아|하윤|서아|시우|아린|은우|로운|수아|건우|채아|준서|도윤|지호|예린|이안|유나|소윤|민준|별빛반|햇님반|살유치원)/g;

test("주소로 열리는 새 화면에 시안의 이름과 반이 남아 있지 않다", () => {
  assert.ok(v2.length > 30 && screens.length > 0, "검사할 화면을 찾지 못했다");
  assert.deepEqual(v2.flatMap((f) => [...read(f).matchAll(SAMPLE)].map((m) => `${f.slice(src.length + 1)}: ${m[0]}`)), []);
});

test("시안에서 옮긴 화면에 고정된 숫자가 남아 있지 않다", () => {
  const text = (code) => [...code.matchAll(/>([^<>{}()=;]*)</g), ...code.matchAll(/\b[tm]: "([^"]*)"/g)].map((m) => m[1].trim());
  assert.deepEqual(screens.flatMap((f) => text(read(f)).filter((t) => /\d/.test(t)).map((t) => `${f.slice(src.length + 1)}: ${t}`)), []);
});
