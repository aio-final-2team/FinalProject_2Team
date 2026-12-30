import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { draw, readingLineInput } = await fixture(`
 import { renderToStaticMarkup } from 'react-dom/server';
 export { readingLineInput } from '@/components/ReadingReview';
 import { ReadingReview } from '@/components/ReadingReview';
 export const draw = (review) => { globalThis.review = review; return renderToStaticMarkup(<ReadingReview id="[TEST]" />); };
`, {
 '@/api/documents': 'export const useDocument = () => ({ data: { reading_review: globalThis.review } });',
 '@/api/client': 'export class ApiError extends Error {}; export const api=()=>{}; export const fetchBlobUrl=()=>Promise.resolve("blob:test");',
 '@tanstack/react-query': 'export const useQueryClient=()=>({}); export const useMutation=()=>({mutate(){},isPending:false});',
 '@/components/Sheet': 'export const Sheet=({full})=><span data-full={!!full}/>;',
});
const line = (id) => ({id, page:1, text:'[TEST] 10월 15일 소풍', has_box:true});
test('그림과 글 한 줄마다 맞아요·고치기만 보여 줘요', () => {
 const html=draw({lines:[line('0'),line('1')], notes:[]});
 assert.match(html,/그림과 다를 수 있는 곳 2군데/);
 assert.equal((html.match(/>맞아요</g)||[]).length,2);
 assert.equal((html.match(/>고치기</g)||[]).length,2);
 assert.doesNotMatch(html,/Jev|점수|AI/);
});
test('줄을 처리하면 개수가 줄고 모두 끝나면 칸이 사라져요',()=>{
 assert.match(draw({lines:[line('1')],notes:[]}),/1군데/);
 assert.equal(draw({lines:[],notes:[]}), '');
 assert.equal(draw(null), '');
});
test('맞춰 보지 못한 쪽 안내는 줄이 없어도 남아요',()=>{
 const html=draw({lines:[],notes:['2쪽은 그림과 맞춰 보지 못했어요. 원문을 봐 주세요.']});
 assert.match(html,/2쪽은 그림과 맞춰 보지 못했어요/);
 assert.doesNotMatch(html,/0군데|<button/);
});

test('붙여 넣은 줄바꿈을 빈칸으로 바꾸고 다른 글자는 그대로 둬요',()=>{
 assert.equal(readingLineInput('첫줄\r\n둘째\n셋째\r넷째\u2028다섯째\u2029끝'), '첫줄 둘째 셋째 넷째 다섯째 끝');
 assert.equal(readingLineInput('## [TEST]  준비물: 물통'), '## [TEST]  준비물: 물통');
});

test("[TEST] 원문 크게 보기는 전체 화면 시트를 써요",()=>{
 assert.match(draw({lines:[line("zoom")],notes:[]}), /data-full="true"/);
});
