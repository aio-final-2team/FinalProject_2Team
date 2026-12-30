import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

const { draw } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import InboxV2 from '@/v2/live/InboxV2';
  export const draw = payload => { globalThis.__inboxProjection = payload; return renderToStaticMarkup(<MemoryRouter><InboxV2 /></MemoryRouter>); };
`, {
  '@tanstack/react-query': `export const useQuery = () => ({ data: globalThis.__inboxProjection }); export const useQueries = () => []; export const useQueryClient = () => ({});`,
  '@/components/Brand': `export const SymbolMark = () => <span>온</span>;`,
  '@/app/session': `export const useSession = () => ({user:{id:'[TEST] teacher'}});`,
  '@/api/cards': `export const readInbox = async () => globalThis.__inboxProjection;`,
  '@/api/client': `export class ApiError extends Error {} export const api = async () => ({});`,
  '@/api/requests': `export const useAiAnswered = () => ({data:[]}); export const TYPE_LABEL = {inquiry:'문의',consultation:'상담'};`,
  '@/api/reviews': `export const useReviewList = () => ({data:[]}); export const useFollowups = () => ({left:[],byCard:new Map()});`,
  '@/v2/live/ThreadActions': `export const ReasonSheet = () => null; export const dayText = d => d; export const submitAction = async () => {};`,
  '@/v2/live/ListRow': `export const ListRow = ({title}) => <a>{title}</a>;`,
  '@/v2/live/useFold': `export const FoldList = ({items,children}) => items.map(children);`,
});

test('[TEST] 선생님 차례는 서버 집계 숫자를 쓰고 받은 판단 필요 글을 그대로 보여요', () => {
  const html = draw({total:51, summary:{teacher_now:51,teacher_waiting:4}, items:[
    {id:'[TEST] reply',kind:'reply_draft',version:1,status:'pending',status_label:'확인 필요',inbox_filter:'uncertain',request_type:'inquiry',title:'[TEST] 판단할 글',is_urgent:false},
  ]});
  assert.match(html, /선생님 차례<b class="num">51/);
  assert.match(html, /대기 중<b class="num">4/);
  assert.match(html, /먼저 정할 글 1/);
  assert.match(html, /일반으로/);
  assert.match(html, /더 보기/);
});

test('글 화면도 원장님께 올린 글은 직접 정하지 않아요', () => {
  const thread = readFileSync('src/v2/live/ThreadV2.tsx', 'utf8');
  assert.match(thread, /const judge = [^\n]*!reported/);
});
