import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { render } = await fixture(`
  import Page from '@/v2/live/AiAnsweredV2';
  import { MemoryRouter } from 'react-router';
  import { renderToStaticMarkup } from 'react-dom/server';
  export const render = () => renderToStaticMarkup(<MemoryRouter><Page /></MemoryRouter>);
`, {
  '@/api/requests': `export const TYPE_LABEL = {}, useAiAnswered = () => ({}), useRequest = () => ({
    data: {request: {}, messages: globalThis.notices}
  });`,
  '@/v2/live/media': 'export const EvidenceChips = () => null;',
  '@/v2/live/Icons': 'export const Back = () => null;',
  '@/v2/live/OnState': 'export const Who = () => null, LoadFail = Who, OnSay = ({say}) => <b>{say}</b>;',
});
test('[TEST] 1-16 발송한 안내마다 문구가 달라도 사유를 연결한다', () => {
  globalThis.notices = [
    { id: 1, sender_type: 'agent', body: '연락처는 원에서 알려 드리기 어려워요', scope_notice_kind: 'others_privacy' },
    { id: 2, sender_type: 'agent', body: '결제는 앱에서 못 해요', scope_notice_kind: 'payment' },
  ];
  assert.match(render(), /다른 가정의 개인정보.*원비 결제 문의/);
  globalThis.notices = [{id: 3, sender_type: 'agent', body: '원비 결제'}];
  assert.doesNotMatch(render(), /원비 결제 문의/);
  globalThis.notices = [{id: 4, sender_type: 'agent', body: '원장님이 답해요', scope_notice_kind: 'fee'}];
  assert.match(render(), /원장님 확인/);
  assert.doesNotMatch(render(), /답할 일은 없어요/); /* 비용 문의는 원장님 답이 남아 있다 */
  delete globalThis.notices;
});
