import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { draw } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { Found } from '@/v2/parent/BuddyFound';
  export const draw = (what) => renderToStaticMarkup(<MemoryRouter><Found look={{what,from:'2027-02-08',to:'2027-02-08'}} child={{id:'child'}} name="아이" /></MemoryRouter>);
`, {
  '@/app/session': 'export const useSession=()=>({role:"parent",user:{id:"parent"}});',
  '@/v2/parent/data': 'export const md=d=>d; export const notesOn=d=>({queryKey:["notes",d]}); export const useBus=()=>({});',
  '@/v2/parent/Todo': 'export const ConsultLine=()=>null; export const ReqLine=()=>null;',
  '@tanstack/react-query': `export const useQueries=()=>[{data:[],isPending:false}];
    export const useMutation=()=>({}); export const useQueryClient=()=>({});
    export const useQuery=({queryKey,select})=>{const data=queryKey[0]==='meals'
      ? [{date:'2027-02-08',meals:[{meal:'점심',dishes:[{name:'밥',numbers:[],names:{}}]}],missing:[]}]
      : {items:[{date:'2027-02-08',title:'행사',document_title:'자료'}],closed_days:[]}; return {isPending:false,data:select?select(data):data};};`,
});

test('[TEST] 식단과 원 일정 출처는 답에서 찾은 날짜로 열어요', () => {
  assert.match(draw('meal'), /href="\/parent\/all\/meals\?date=2027-02-08"/);
  assert.match(draw('calendar'), /href="\/parent\/schedule\?date=2027-02-08"/);
});

test("[TEST] 출처 날짜는 실제 달력의 날짜만 받아요", async () => {
  const { calendarDate } = await fixture(`export { calendarDate } from "@/domain/calendar";`);
  for (const day of [null, "", "2027-02-29", "2027-13-01", "2027-2-08", "bad"]) assert.equal(calendarDate(day), null);
  assert.equal(calendarDate("2028-02-29"), "2028-02-29");
});
