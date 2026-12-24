// 고치기 전 화면(develop d1ccbe2bd)의 낱말 규칙에 두 문항 묶음을 그대로 넣어 어디로 가는지 세요. AI는 안 써요.
// 레포 맨 위에서: node data/evaluation/결정_근거/2026-12-23/직접_쓴_글을_카드로/지금_화면.mjs
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';

const screen = execFileSync('git', ['show', 'd1ccbe2bd:apps/web/src/v2/live/AskV2.tsx'], { encoding: 'utf8' });
const rule = screen.slice(screen.indexOf('const TASKS'), screen.indexOf('const who ='));
const route = new Function(`${stripTypeScriptTypes(rule)}; return route;`)();
const rows = [];
for (const file of ['문항.json', '문항_새것.json']) {
  const count = {};
  for (const item of JSON.parse(readFileSync(new URL(file, import.meta.url), 'utf8'))) {
    const to = route(item.글);
    const where = !to ? 'AI로 감' : to.clarify ? '되묻기' : item.갈래 === '문서' ? '카드' : to.tasks.join() === item.카드 ? '그 카드만' : to.tasks.includes(item.카드) ? '그 카드와 다른 카드' : '다른 카드';
    (count[item.갈래] ??= {})[where] = (count[item.갈래][where] ?? 0) + 1;
    rows.push({ 묶음: file, 번호: item.번호, 갈래: item.갈래, 글: item.글, 간곳: where, 카드: to?.tasks ?? [] });
  }
  console.log(file, JSON.stringify(count));
}
writeFileSync(new URL('지금_화면.jsonl', import.meta.url), rows.map((row) => JSON.stringify(row) + '\n').join(''));
