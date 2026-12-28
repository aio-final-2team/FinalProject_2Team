import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { fixture, shells } from './render.mjs';

// 상태와 효과만 직접 진행하고 실제 화면·클릭 처리·쿼리 코드를 써요. 
const react = `export * from 'react';
  export function useState(initial) {
    const s = globalThis.flow, i = s.index++;
    if (!(i in s.state)) s.state[i] = typeof initial === 'function' ? initial() : initial;
    return [s.state[i], v => { s.state[i] = typeof v === 'function' ? v(s.state[i]) : v; }];
  }
  export const useEffect = fn => { globalThis.flow.effects.push(fn); };`;
const photos = {...shells, react,
  '@/api/classPhotos': 'export const useClassPhotos = () => ({day:{data:globalThis.flow.day}});',
  '@/components/Sheet': 'export const Sheet = () => null;',
  '@/features/notes/compose/FaceSheet': 'export const FaceSheet = () => null;',
  '@/features/notes/compose/QueryErrorInline': 'export const QueryErrorInline = () => null;',
};
afterEach(() => { delete globalThis.flow; delete globalThis.window; });
const reset = () => { globalThis.window = {scrollTo:()=>{}}; globalThis.flow = {index:0,state:[],effects:[],buttons:{},
  day:{items:[{id:'a',status:'ready',faces:[]}],review:[{photo_id:'a',decision:'ambiguous'}]},
  saved:{activities:'관찰한 활동이에요.',supplies:'',activityItems:[],coverPhotoId:null}}; };
const flush = () => { for (const fn of globalThis.flow.effects.splice(0)) fn(); };

test('[TEST] 얼굴 확인 성공은 같은 날짜 쿼리를 갱신하고 대표 후보를 돌려줘요', async () => {
  const {run} = await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
    import {QueryClient,QueryClientProvider,QueryObserver} from '@tanstack/react-query';
    import {useClassPhotos} from '@/api/classPhotos'; import {PhotosCard} from '@/features/notes/compose/PhotosCard';
    export async function run() {
      const qc = new QueryClient({defaultOptions:{queries:{retry:false,gcTime:0}}});
      const key = ['class-photos','c','d'];
      const initial = {items:[{id:'a',status:'ready',faces:[]}],review:[{photo_id:'a'}]};
      let assigned=false, reads=0, assignment;
      globalThis.photoApi = async (url,opts) => {if(opts?.method==='PATCH'){assigned=true;return {};}
        reads++;return {...initial,review:assigned?[]:initial.review};};
      qc.setQueryData(key,initial); qc.setQueryData(['class-photos','c','other'],initial);
      const observer = new QueryObserver(qc,{queryKey:key,staleTime:Infinity,queryFn:()=>globalThis.photoApi('day')});
      const unsubscribe=observer.subscribe(()=>{});
      function App(){assignment=useClassPhotos('c','d').assign;
        return <MemoryRouter><PhotosCard cid="c" date="d" picked={[]} onPick={()=>{}} onCover={()=>{}}/></MemoryRouter>;}
      const render=()=>renderToStaticMarkup(<QueryClientProvider client={qc}><App/></QueryClientProvider>);
      try {const before=render(); await assignment.mutateAsync({photo:'a',face:'f',child:'kid'});
        return {before,after:render(),reads,other:qc.getQueryState(['class-photos','c','other']).isInvalidated};
      }finally{unsubscribe();qc.clear();delete globalThis.photoApi;}
    }`, {...shells,
    '@/api/client':'export class ApiError extends Error {}; export const api = (...args) => globalThis.photoApi(...args);',
    '@/components/Sheet':photos['@/components/Sheet'],
    '@/features/notes/compose/FaceSheet':photos['@/features/notes/compose/FaceSheet'],
    '@/features/notes/compose/QueryErrorInline':photos['@/features/notes/compose/QueryErrorInline'],
  });
  const r=await run();
  assert.doesNotMatch(r.before,/aria-label="대표 사진으로 고르기"/);
  assert.match(r.after,/aria-label="대표 사진으로 고르기"/);
  assert.doesNotMatch(r.after,/확인할 얼굴/);
  assert.equal(r.reads,1); assert.equal(r.other,false);
});

test('[TEST] 저장된 대표도 확인할 얼굴이 남으면 내리고 확인 뒤 다시 골라요', async () => {
  reset();
  const {render}=await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
    import {PhotosCard} from '@/features/notes/compose/PhotosCard';
    export const render=cover=>{globalThis.flow.index=0;return renderToStaticMarkup(<MemoryRouter>
      <PhotosCard cid="c" date="d" picked={['a']} onPick={()=>{}} cover={cover} onCover={v=>globalThis.flow.cleared=v}/></MemoryRouter>);};`,photos);
  assert.doesNotMatch(render('a'),/>대표<|ring-\[3px\]/);
  flush(); assert.equal(globalThis.flow.cleared,null);
  globalThis.flow.day.review=[];
  assert.match(render(null),/aria-label="대표 사진으로 고르기"/);
  assert.match(render('a'),/aria-label="대표 사진, 누르면 뺍니다"/);
});

async function composeFixture(){
  const source=(await readFile('src/features/notes/NotesPage.tsx','utf8')).replaceAll('from "./','from "@/features/notes/');
  return fixture(`${source}
    import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
    export const render=()=>{globalThis.flow.index=0;globalThis.flow.buttons={};
      return renderToStaticMarkup(<MemoryRouter><Compose onStarted={()=>{}}/></MemoryRouter>);};`,{
    ...photos,
    '@/app/session':'export const useSession=()=>({user:{classroom_ids:["c"],display_name:"선생님"}});',
    '@/features/notes/notebookCtx':'export const useNotebook=()=>null;',
    '@/features/notes/composeDraft':`export const loadCompose=()=>globalThis.flow.saved;
      export const saveCompose=(...args)=>{globalThis.flow.persisted=args[2];}; export const clearCompose=()=>{};`,
    '@/api/notes':`export const useChildren=()=>({data:[{id:'kid',display_name:'아이'}]});
      export const useCreateDraft=()=>({mutate:body=>{globalThis.flow.draft=body;}});
      export const loadInputId=()=>null,saveInputId=()=>{},useDraftJob=()=>({}),useNotePage=()=>({}),useNotes=()=>({}),usePatchNote=()=>({}),useRegenerate=()=>({}),useResetNotes=()=>({}),useSendNotes=()=>({});`,
    '@/features/records/store':'export const useRecords=()=>({records:{kid:[{}]},memoOf:()=>"관찰 기록이에요."});',
    '@/api/care':'export const useCareRequests=()=>({data:[]});',
    '@/api/meals':'export const useNextMeal=()=>({data:null});',
    '@/features/notes/compose/useSuggest':`export const useSuggestActivities=()=>({isError:!!globalThis.flow.failed,mutate:ids=>{globalThis.flow.suggested=ids;}});
      export {suggestionFailure} from '@/features/notes/compose/useSuggest.ts';`,
    '@/components/Dock':`export const Dock=({children,reason})=><div>{reason}{children}</div>;
      export const BackRow=({children})=><div>{children}</div>;
      export const PrimaryButton=({children,onClick,disabled})=>{globalThis.flow.buttons[children]={onClick,disabled};return <button disabled={disabled}>{children}</button>;}; export const SubButton=PrimaryButton;`,
    '@/components/QueryState':'export const QueryState=()=>null;',
    '@/components/Toast':'export const useToast=()=>()=>{};',
    '@/components/ScreenTop':'export const ScreenTop=()=>null;',
    '@/components/BellLink':'export const BellLink=()=>null;',
    '@/components/Brand':'export const SymbolMark=()=>null;',
  });
}

test('[TEST] 확인할 얼굴만 남아도 대표 없이 활동 찾기와 직접 쓴 초안을 진행해요',async()=>{
  reset(); const {render}=await composeFixture();
  render();flush();
  assert.doesNotMatch(render(),/대표 사진 1장을 골라 주세요/);
  assert.ok(!globalThis.flow.buttons['사진 속 활동 찾기'].disabled);
  globalThis.flow.buttons['사진 속 활동 찾기'].onClick();
  assert.deepEqual(globalThis.flow.suggested,['a']);
  globalThis.flow.failed=true;render();
  assert.ok(!globalThis.flow.buttons['다시 찾기'].disabled);
  assert.ok(!globalThis.flow.buttons['활동 글 직접 적고 계속'].disabled);
  globalThis.flow.buttons['활동 글 직접 적고 계속'].onClick();render();
  globalThis.flow.buttons['아이별 초안 만들기'].onClick();
  assert.equal(globalThis.flow.draft.activities,'관찰한 활동이에요.');
  assert.deepEqual(globalThis.flow.draft.child_memos,[{child_id:'kid',memo:'관찰 기록이에요.'}]);
  assert.equal(globalThis.flow.draft.activity_items,undefined);
});

test('[TEST] 대표로 고를 사진이 남아 있으면 대표 1장은 그대로 골라야 해요',async()=>{
  reset(); globalThis.flow.day.items.push({id:'b',status:'ready',faces:[]}); const {render}=await composeFixture();
  render();flush();
  assert.match(render(),/대표 사진 1장을 골라 주세요/);
  assert.equal(globalThis.flow.buttons['사진 속 활동 찾기'].disabled,true);
});

test('[TEST] 저장된 확정 화면에서도 확인할 얼굴이 남은 대표를 초안에 싣지 않아요',async()=>{
  reset();globalThis.flow.saved.coverPhotoId='a';
  globalThis.flow.saved.activityItems=[{title:'반 활동',text:'관찰한 활동이에요.',sources:['teacher'],confirmed:true,cover_photo_id:'a',photo_ids:['a']}];
  const {render}=await composeFixture();
  assert.doesNotMatch(render(),/alt="대표 사진"/);
  globalThis.flow.buttons['아이별 초안 만들기'].onClick();
  assert.equal(globalThis.flow.draft.activity_items[0].cover_photo_id,null);
  flush();assert.equal(globalThis.flow.persisted.coverPhotoId,null);
});
