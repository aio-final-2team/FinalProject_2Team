import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { html } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { Markdown } from '@/components/Markdown';
  export const html = (text) => renderToStaticMarkup(<Markdown text={text} />);
`);
const tds = (text) => [...html(text).matchAll(/<td[^>]*>(.*?)<\/td>/g)].map((m) => m[1]);
const table = (row) => `| 날짜 | 점심 |\n| --- | --- |\n${row}`;

test('표 칸 안 <br>은 줄로 나뉘고 다른 태그는 글자로 남아요', () => {
  assert.deepEqual(tds(table('| 12-28(월) | 쌀밥<br>미역국(5.6) |')), ['12-28(월)', '쌀밥<br/>미역국(5.6)']);
  assert.deepEqual(tds(table('| **가**<BR/>나<br />다 | <i>라</i> |')), ['<b>가</b><br/>나<br/>다', '&lt;i&gt;라&lt;/i&gt;']);
  assert.match(html('| 가<br>나 | 다 |'), /<th[^>]*>가<br\/>나<\/th>/);
  assert.match(html('표 밖<br>글'), /표 밖&lt;br&gt;글/);
});

test('표 칸 글의 \\|는 칸을 나누지 않고 | 글자로 보여요', () => {
  assert.deepEqual(tds(table('| 간식 | 우유\\|두유 |')), ['간식', '우유|두유']);
  assert.deepEqual(tds(table('| 간식 |  |')), ['간식', '']);
});

test('칸을 나누는 줄만 있는 표가 섞여도 나머지 글은 그대로 보여요', () => {
  const out = html('앞 글\n\n| --- | --- | --- |\n\n뒤 글');
  assert.match(out, /앞 글.*뒤 글/);
  assert.doesNotMatch(out, /<table/);
});
