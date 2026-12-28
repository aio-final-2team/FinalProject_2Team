import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { render } = await fixture(`
  import { ClassCommunity } from '@/features/feed/ClassCommunity';
  import { renderToStaticMarkup } from 'react-dom/server';
  export const render = () => renderToStaticMarkup(<ClassCommunity classroomId="c" viewerId="p" />);
`, {
  react: 'export const useState = v => [typeof v === "function" ? v() : v === false ? true : v, () => {}];',
  '@tanstack/react-query': `export const useQueryClient = () => ({}), useMutation = () => ({}),
    useQuery = ({queryKey}) => ({data:queryKey[0] === 'class-missed' ? globalThis.missed : {items:[]}});`,
  '@/api/client': 'export const api = () => {};',
  '@/components/Button': 'export const Button = () => null;',
  '@/components/QueryState': 'export const QueryState = ({children}) => children;',
});
test('[TEST] 7-5 같은 반의 요약은 한 줄도 네 줄도 그대로 보여 준다', () => {
  for (const count of [1,2,3,4]) {
    const summary = Array.from({length:count}, (_,i) => `[TEST] 소식 ${i+1}`);
    globalThis.missed = {summary, post_count:count, status:'ok', conflicts:[]};
    const html = render();
    assert.equal(html.match(/소식 [0-9]/g)?.length, count);
    assert.doesNotMatch(html, /요약을 불러오지 못했어요/);
  }
  delete globalThis.missed;
});
