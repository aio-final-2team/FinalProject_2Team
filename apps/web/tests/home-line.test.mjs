import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

const { lineOf, reviewActions } = await fixture(`export { lineOf, reviewActions } from '@/v2/live/cardState';`);

test('홈 줄은 한 건이면 그 일, 여러 건이면 누구 외 몇 건으로 적어요', () => {
  assert.equal(lineOf('나래 상담 준비 확인', '나래', 1, '확인할 상담'), '나래 상담 준비 확인');
  assert.equal(lineOf('나래 상담 준비 확인', '나래', 3, '확인할 상담'), '나래 외 2건');
});

test('서버가 이름을 안 주면 지어내지 않고 건수로 적어요', () => {
  assert.equal(lineOf('문의 확인', null, 2, '확인할 글'), '확인할 글 2건');
});

test("새 화면 어디에도 없앤 '확인을 기다리는 일'로 가는 길이 없어요", () => {
  for (const f of readdirSync('src/v2/live').filter((x) => /\.tsx?$/.test(x)))
    assert.doesNotMatch(readFileSync(`src/v2/live/${f}`, 'utf8'), /["'`]\/teacher\/checks/, f);
});

const { reviewLine, rowLine, correctionHtml } = await fixture(`import { createElement } from 'react'; import { renderToStaticMarkup } from 'react-dom/server'; import { CorrectionCopy } from '@/v2/live/ReviewsV2'; export { reviewLine, rowLine } from '@/v2/live/ReviewsV2'; export const correctionHtml = (text) => renderToStaticMarkup(createElement(CorrectionCopy, { text }));`, { '@/components/Icon': 'export const Icon = () => null;', '@/components/Brand': `export const Buddy = () => null; export const BuddyMotion = () => null; export const SymbolMark = () => null; export const Wordmark = () => null; export const MainLogo = () => null;`, '@/v2/live/media': `export const useKids = () => ({}); export const useClassId = () => ''; export const EvidenceChips = () => null;` });
const review = (work_type, more = {}) => ({ id: 'r', version: 1, kind: 'needs_info', reason: '', child_name: null, allowed_actions: ['confirm', 'recheck'], target: { work_type, source_kind: 'x', source_id: 's', card_id: null }, ...more });

test('드문 확인은 서버가 준 종류와 이유로 무슨 일인지 적어요', () => {
  assert.equal(reviewLine(review('consult_prep', { child_name: '나래' })), '나래 상담 준비 확인');
  assert.equal(reviewLine(review('consultation', { child_name: '나래', allowed_actions: ['confirm', 'recheck', 'create_followup'] })), '나래 상담 부탁이 있어요');
  const both = (type, work) => reviewLine(review(work, { child_name: '나래', allowed_actions: ['create_followup'] }), type);
  assert.equal(both('inquiry', 'consultation'), '나래 문의와 상담이 함께 왔어요');
  assert.equal(both('complaint', 'consultation'), '나래 민원과 상담이 함께 왔어요');
  assert.equal(both('consultation', 'inquiry'), '나래 상담과 문의가 함께 왔어요');
  assert.equal(both('consultation', 'consultation'), '나래 상담 부탁이 하나 더 있어요');
  assert.equal(reviewLine(review('daily_note', { reason: '문구 변경', hold_codes: ['H5'] })), '쓸 기록이 없어요');
  assert.equal(reviewLine(review('photo')), '사진 확인');
  assert.equal(reviewLine(review('daily_note', { reason: 'H5 검사 통과 후 H2', hold_codes: ['H2'] })),
    'AI가 작업을 마치지 못했어요. 다시 점검해 주세요');
  assert.equal(reviewLine(review('photo', { reason: '[TEST] 비공개 010-0000-0000' })), '사진 확인');
});

test("홈 줄에 '그 밖'과 '오늘 케어'가 없어요", () => {
  assert.match(readFileSync('src/v2/live/AgentSummary.tsx', 'utf8'), /const PLACES = \["받은함", "알림장", "상담", "사진", "일정"\];/);
});

test('확인만 하면 되는 일에는 다시 점검이 없고, 확인으로 안 풀리는 일에는 남아요', () => {
  const both = ['confirm', 'recheck'];
  assert.deepEqual(reviewActions({ allowed_actions: both, confirm_resolves: true, reason: 'H5 안내를 읽었어요' }), ['confirm']);
  assert.deepEqual(reviewActions({ allowed_actions: both, reason: '상담 준비' }), both);
  assert.deepEqual(reviewActions({ allowed_actions: both, confirm_resolves: false, reason: 'H6 · 위험 판단 불확실' }), both);
  assert.deepEqual(reviewActions({ allowed_actions: ['recheck'], confirm_resolves: true }), ['recheck']);
});

test('정정 글은 저절로 나가지 않는다고 말하고 복사할 수 있어요', () => {
  const html = correctionHtml('겨울 별 축제 날짜는 1월 27일이에요.');
  assert.match(html, /보호자에게 저절로 보내지 않아요/);
  assert.match(html, /<button type="button" class="btn sm gray">글 복사<\/button>/);
  assert.match(correctionHtml(''), /<button[^>]*disabled/);
});

test('정정 안내가 여럿이면 목록에서 어느 행사인지 보여요', () => {
  assert.equal(rowLine(review('correction', { request_preview: '겨울 별 축제 날짜를 정정합니다.' })), '겨울 별 축제 날짜를 정정합니다.');
  assert.notEqual(rowLine(review('consultation', { request_preview: '상담하고 싶어요.' })), '상담하고 싶어요.');
});
