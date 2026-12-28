import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 서버 care_read._quoted와 같은 답을 내야 한다. 같은 표를 tests/unit/test_care_read_quotes.py가 서버 함수로 돌린다. */
const { quoted } = await fixture(`export { quoted } from '@/v2/parent/quoted';`);

test('보낼 말에 글자 그대로 있는 값만 남겨요(숫자·단위를 자른 값은 다른 값)', () => {
  for (const [value, body, kept] of JSON.parse(readFileSync('tests/quoted-cases.json', 'utf8')))
    assert.equal(quoted(value, body), kept, `${value} / ${body}`);
});
