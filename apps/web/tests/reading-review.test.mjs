import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { draw } = await fixture(`
 import { renderToStaticMarkup } from 'react-dom/server';
 import { ReadingReview } from '@/components/ReadingReview';
 export const draw = (review) => { globalThis.review = review; return renderToStaticMarkup(<ReadingReview id="[TEST]" />); };
`, {
 '@/api/documents': 'export const useDocument = () => ({ data: { reading_review: globalThis.review } });',
 '@/api/client': 'export class ApiError extends Error {}; export const api=()=>{}; export const fetchBlobUrl=()=>Promise.resolve("blob:test");',
 '@tanstack/react-query': 'export const useQueryClient=()=>({}); export const useMutation=()=>({mutate(){},isPending:false});',
 '@/components/Sheet': 'export const Sheet=()=>null;',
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
