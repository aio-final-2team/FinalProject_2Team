import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const makeItems = (count, prefix = '2026-12') =>
  Array.from({ length: count }, (_, i) => ({
    date: `${prefix}-${String(i + 1).padStart(2, '0')}`,
    end_date: null,
    title: `[TEST] 일정 ${i + 1}`,
    document_title: '[TEST] 자료',
  }));

const renderCal = async (items) => {
  globalThis.__calItems = items;
  const { draw } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import { Found } from '@/v2/parent/BuddyFound';
    export const draw = () => renderToStaticMarkup(
      <MemoryRouter>
        <Found look={{ what: 'calendar', from: '2026-12-01', to: '2026-12-31' }} child={{ id: 'child' }} name="하늘" />
      </MemoryRouter>
    );
  `, {
    '@/app/session': 'export const useSession=()=>({role:"parent",user:{id:"parent"}});',
    '@/v2/parent/data': 'export const md=d=>d; export const notesOn=d=>({queryKey:["notes",d]}); export const useBus=()=>({});',
    '@/v2/parent/Todo': 'export const ConsultLine=()=>null; export const ReqLine=()=>null;',
    '@tanstack/react-query': `export const useQueries=()=>[];
      export const useMutation=()=>({}); export const useQueryClient=()=>({});
      export const useQuery=({select})=>{const data={items:globalThis.__calItems,closed_days:[]}; return {isPending:false,isError:false,data:select?select(data):data};};`,
  });
  return draw();
};

test('[TEST] 일정이 7개 이하일 때는 모두 보이고 원 일정 모두 보기 링크가 없어요', async () => {
  const html = await renderCal([
    ...makeItems(5, '2027-01'),
    { date: '2027-01-29', end_date: null, title: '생일잔치', document_title: '1월 가정통신문' },
  ]);
  assert.match(html, /생일잔치/);
  assert.match(html, /href="\/parent\/schedule\?date=2027-01-29"/);
  assert.doesNotMatch(html, /원 일정 모두 보기/);
});

test('[TEST] 일정이 7개를 넘으면 앞 7개와 원 일정 모두 보기 링크를 함께 보여 줘요', async () => {
  const html = await renderCal(makeItems(11, '2026-12'));
  assert.match(html, /\[TEST\] 일정 7/);
  assert.doesNotMatch(html, /\[TEST\] 일정 8/);
  assert.match(html, /href="\/parent\/schedule"[^>]*>원 일정 모두 보기<\/a>/);
});
