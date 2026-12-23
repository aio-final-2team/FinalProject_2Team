import assert from 'node:assert/strict';
import test from 'node:test';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { default: AskV2, cardsIn } = await fixture(`export { default, cardsIn } from '@/v2/live/AskV2';`, {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/components/useSheetBack': 'export const useSheetBack = () => {};',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-23" }); export const EditField = () => null; export const EvidenceChips = EditField;',
});

test('서버의 정해진 문장만 카드로 바꾸고 다른 답은 글로 둬요', () => {
  assert.deepEqual(cardsIn("위의 '남은 업무' 버튼에서 바로 볼 수 있어요."), ['left']);
  assert.deepEqual(cardsIn("위의 '오늘 일정', '상담 준비' 버튼에서 바로 볼 수 있어요."), ['today', 'consult']);
  for (const text of ['', '위의  버튼에서 바로 볼 수 있어요.', "준비물은 위의 '남은 업무' 버튼에서 바로 볼 수 있어요."])
    assert.deepEqual(cardsIn(text), []);
});

test('되묻기가 저장된 옛 대화는 다시 시도할 수 있게 열고, 카드는 그대로 열어요', () => {
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: () => JSON.stringify([{ id: 1, q: '내일 준비물 있나요?', clarify: true }, { id: 2, q: '남은 업무', tasks: ['left'] }]) };
  const html = renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(AskV2)));
  assert.equal(html.match(/>다시 시도</g).length, 1);
  assert.match(html, /필요한 자료를 불러오고 있어요\./);
});
