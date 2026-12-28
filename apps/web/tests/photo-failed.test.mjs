import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('사진 날짜는 유효한 과거 날짜만 선택해요', async () => {
  const { photoDate } = await fixture(`export {photoDate} from '@/features/notes/photos/photoDate';`);
  const today = '2026-12-01';
  for (const bad of ['', '2026-2-01', '2026-02-30', '2026-12-02']) assert.equal(photoDate(bad, today), today);
  assert.equal(photoDate(null, today), today);
  assert.equal(photoDate('2026-11-30', today), '2026-11-30');
});

test('실패 사진 알림은 본문 날짜로 활동 사진을 열어요', async () => {
  const { failedPhotoPath } = await fixture(`export {failedPhotoPath} from '@/features/notes/photos/photoDate';`);
  assert.equal(failedPhotoPath({body:'11월 30일 사진 2장을 정리하지 못했어요.',deliver_after:'2026-12-01T09:00:00+09:00'}), '/teacher/photos?date=2026-11-30');
  assert.equal(failedPhotoPath({body:'12월 31일 사진 1장을 정리하지 못했어요.',deliver_after:'2027-01-02T09:00:00+09:00'}), '/teacher/photos?date=2026-12-31');
  assert.equal(failedPhotoPath({body:null,deliver_after:'2026-12-01T09:00:00+09:00'}), '/teacher/photos');
});

test('실패 안내 문장은 서버 알림 본문과 맞아요', async () => {
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../../api/app/modules/photos/class_photos.py', import.meta.url), 'utf8');
  assert.match(source, /월 \{taken_on\.day\}일 사진/);
});

test('v2 사진 실패 알림과 다른 알림의 이동 경로를 확인해요', async () => {
  const { notificationPath } = await fixture(`export {notificationPath} from '@/v2/live/MoreV2';`, {
    '@/v2/live/OnState': `export const LoadFail=()=>null; export const LoadFailLine=LoadFail; export const Fail=LoadFail; export const OnState=LoadFail;`,
    '@/components/Toast': `export const useToast=()=>()=>{};`,
    '@/app/session': `export const useSession=()=>({});`,
    '@/api/client': `export class ApiError extends Error{}; export const api=()=>{};`,
    '@/api/documents': `export const DOC_TYPE_LABEL={}; export const useDocuments=()=>({});`,
    '@/api/memory': `export const isDeletable=()=>false; export const KIND_LABEL={}; export const REASON_LABEL={}; export const useDeleteMemory=()=>({}); export const useMemories=()=>({}); export const statusOf=()=>undefined; export const useRuleDecision=()=>({}); export const useSavedAnswerStatus=()=>({});`,
    '@/api/account': `export const RELATION_LABEL={}; export const useDecideJoinRequest=()=>({}); export const useJoinRequests=()=>({});`,
    '@/api/requests': `export const TYPE_LABEL={};`,
    '@/api/staff': `export const calendarQuery=()=>({}); export const useConfirmEvent=()=>({}); export const BUSY_LABEL={}; export const kstDate=()=>''; export const kstDay=()=>''; export const kstHm=()=>''; export const useBusyBlocks=()=>({}); export const useCreateBusyBlock=()=>({}); export const useDeleteBusyBlock=()=>({}); export const useNotificationSettings=()=>({}); export const useSaveNotificationSettings=()=>({});`,
    '@/api/notifications': `export const useNotifications=()=>({}); export const useReadNotification=()=>({});`,
    '@/v2/live/DocUploadSheet': `export default ()=>null;`,
    '@/v2/live/Icons': `export const Back=()=>null; export const Check=()=>null; export const Chev=()=>null; export const Pill=Chev;`,
    '@/v2/live/media': `export const ALLERGY_RE=/.^/; export const dayLong=()=>''; export const dayShort=()=>''; export const Face=()=>null; export const MealImg=()=>null; export const thisWeek=()=>({today:'2026-12-01'}); export const useAllergyNames=()=>({}); export const useClassId=()=>''; export const useKids=()=>({}); export const useMealPhotos=()=>({}); export const useWeekMenu=()=>({});`,
  });
  assert.equal(notificationPath({kind:'class_photo_failed',body:'11월 30일 사진 2장을 정리하지 못했어요.',deliver_after:'2026-12-01T09:00:00+09:00'}), '/teacher/photos?date=2026-11-30');
  assert.equal(notificationPath({kind:'care_requested'}), '/teacher/care');
  assert.equal(notificationPath({kind:'cancelled'}), '/teacher/care');
  assert.equal(notificationPath({kind:'consultation_ending',request_id:'r1'}), '/teacher/consults/r1');
  assert.equal(notificationPath({subject_type:'daily_note'}), '/teacher/notes/past');
  assert.equal(notificationPath({subject_type:'card',subject_id:'c1'}), '/teacher/inbox/c1');
  assert.equal(notificationPath({}), '/teacher/inbox');
});

test('v2 사진 화면은 선택 날짜와 실패 사진 수를 실제로 그려요', async () => {
  const { render } = await fixture(`
    import {renderToStaticMarkup} from 'react-dom/server';
    import {MemoryRouter} from 'react-router';
    import PhotosV2 from '@/v2/live/PhotosV2';
    export function render(path){return renderToStaticMarkup(<MemoryRouter initialEntries={[path]}><PhotosV2/></MemoryRouter>)}
  `, {
    '@/api/classPhotos': `export const useClassPhotos=(cls,date)=>{globalThis.photoDates.push(date);return {day:{data:globalThis.photoDay,isLoading:false,refetch:async()=>{}},upload:{isPending:false},publish:{isPending:false,mutateAsync:async()=>{}}};};`,
    '@/api/consents': `export const useClassroomConsents=()=>({});`,
    '@tanstack/react-query': `export const useQueries=({queries})=>queries.map(()=>({data:{items:[]}}));`,
    '@/api/client': `export class ApiError extends Error{}; export const api=async()=>({items:[]}); export const fetchBlobUrl=async(x)=>x;`,
    '@/api/feed': `export const useCreatePost=()=>({isPending:false,mutateAsync:async()=>{}}); export const usePhotoUrl=()=>({data:''});`,
    '@/v2/live/OnState': `export const OnLine=({children})=><p>{children}</p>; export const OnState=({children,title})=><div>{title}{children}</div>; export const LoadFail=OnState; export const Fail=OnState;`,
    '@/v2/live/Icons': `export const Back=()=>null; export const Check=()=>null; export const Chev=()=>null;`,
    '@/v2/live/media': `export const KidGrid=()=>null; export const dayLong=(d)=>d==='2026-11-30'?'11월 30일 월요일':'12월 1일 화요일'; export const thisWeek=()=>({today:'2026-12-01'}); export const useClassId=()=> 'c'; export const useKids=()=>({data:[]});`,
    '@/v2/live/NotesFlowV2': `export const useTodayNotes=()=>({data:[]});`,
    '@/v2/live/PhotoViewer': `export default ()=>null;`,
    '@/v2/live/RecordSheet': `export default ()=>null;`,
  });
  globalThis.photoDates = [];
  globalThis.photoDay = {items:[{id:'f',status:'failed',file_url:''}],blurry:[],review:[],children:[]};
  let html = render('/teacher/photos?date=2026-11-30');
  assert.equal(globalThis.photoDates.at(-1), '2026-11-30');
  assert.match(html, /정리 못함/);
  assert.match(html, /정리하지 못한 사진 1장을 다시 올려 주세요/);
  assert.doesNotMatch(html, /정리 중/);
  assert.match(html, /11월 30일/);
  assert.match(html, /가정에 보낼 사진 고르기[\s\S]*?0장/);
  assert.doesNotMatch(html, /반 피드에 올리기/); /* 12/23 반 피드는 보호자끼리만 보는 서버 규칙이라 선생님 올리기 칸을 숨김 */
  globalThis.photoDay = {items:[{id:'r',status:'ready',file_url:''},{id:'f',status:'failed',file_url:''}],blurry:[],review:[],children:[]};
  html = render('/teacher/photos?date=2026-11-30');
  assert.match(html, /가정에 보낼 사진 고르기[\s\S]*?0장/);
  globalThis.photoDay = {items:[{id:'f',status:'failed',file_url:''}],blurry:[],review:[],children:[]};
  html = render('/teacher/photos');
  assert.equal(globalThis.photoDates.at(-1), '2026-12-01');
  assert.match(html, /가정에 보낼 사진 고르기[\s\S]*?0장/);
  assert.doesNotMatch(html, /반 피드에 올리기/); /* 12/23 반 피드는 보호자끼리만 보는 서버 규칙이라 선생님 올리기 칸을 숨김 */
  delete globalThis.photoDates;
  delete globalThis.photoDay;
});

test('FacesV2는 선택한 날짜를 조회해요', async () => {
  const { render } = await fixture(`
    import {renderToStaticMarkup} from 'react-dom/server';
    import {MemoryRouter} from 'react-router';
    import FacesV2 from '@/v2/live/FacesV2';
    export function render(path){return renderToStaticMarkup(<MemoryRouter initialEntries={[path]}><FacesV2/></MemoryRouter>)}
  `, {
    '@/api/consents': `export const useClassroomConsents=()=>({data:undefined});`,
    '@/api/client': `export class ApiError extends Error {} export const api=async(path)=>{globalThis.faceUrl=path;return {items:[{id:'p',status:'ready'}],review:[]};};`,
    '@/api/feed': `export const usePhotoUrl=()=>({data:''});`,
    '@tanstack/react-query': `export const useQuery=(options)=>{globalThis.faceOptions=options;return {data:{items:[{id:'p',status:'ready'}],review:[]},isLoading:false,isError:false,refetch:async()=>{}};};`,
    '@/domain/agentNames': `export const AGENT={photo:'사진 AI'};`,
    '@/v2/live/PhotoViewer': `export default ()=>null;`,
    '@/v2/live/Icons': `export const Back=()=>null; export const Check=()=>null; export const Chev=()=>null;`,
    '@/v2/live/OnState': `export const OnState=({children,title})=><div>{title}{children}</div>; export const LoadFail=OnState; export const Fail=OnState;`,
    '@/v2/live/media': `export const AiLine=({children})=><p>{children}</p>; export const Face=()=>null; export const KidGrid=()=>null; export const thisWeek=()=>({today:'2026-12-01'}); export const useClassId=()=> 'c'; export const useKids=()=>({data:[]});`,
  });
  render('/teacher/photos/faces?return=upload&date=2026-11-30');
  assert.deepEqual(globalThis.faceOptions.queryKey, ['v2-photo-day','c','2026-11-30']);
  await globalThis.faceOptions.queryFn();
  assert.equal(globalThis.faceUrl, '/api/v1/classrooms/c/class-photos?taken_on=2026-11-30');
  delete globalThis.faceOptions;
  delete globalThis.faceUrl;
});

test('실제 화면은 실패 사진을 구분하고 처리 중 상태와 혼동하지 않아요', async () => {
  const { renderPhotoPage, renderPhotosCard } = await fixture(`
    import {renderToStaticMarkup} from 'react-dom/server';
    import {MemoryRouter} from 'react-router';
    import {PhotoPage} from '@/features/notes/photos/PhotoPage';
    import {PhotosCard} from '@/features/notes/compose/PhotosCard';
    export function renderPhotoPage(){return renderToStaticMarkup(<MemoryRouter><PhotoPage/></MemoryRouter>)}
    export function renderPhotosCard(){return renderToStaticMarkup(<MemoryRouter><PhotosCard cid="c" date="2026-12-01" picked={[]} onPick={()=>{}} cover={null} onCover={()=>{}}/></MemoryRouter>)}
  `, {
    '@/api/classPhotos': `export const useClassPhotos=()=>({day:{data:{items:[{id:'p1',status:globalThis.photoStatus,file_url:'',faces:[]}],children:[],review:[],blurry:[],unclassified:[]},isError:false},upload:{isPending:false},assign:{},publish:{}});`,
    '@/api/notes': `export const useChildren=()=>({data:[]}); export const useNotes=()=>({data:[]});`,
    '@/app/session': `export const useSession=()=>({user:{classroom_ids:['c']}});`,
    '@/components/ScreenTop': `export const ScreenTop=({title,children})=><header>{title}{children}</header>;`,
    '@/components/AiNote': `export const AiLine=({children})=><p>{children}</p>; export const CheckLine=({children})=><p>{children}</p>;`,
    '@/features/notes/compose/ui': `export const AddPhotoTile=({children})=><div>{children}</div>; export const InlineAction=({children})=><span>{children}</span>; export const Pill=({children})=><span>{children}</span>; export const StepCard=({children,title})=><section><h2>{title}</h2>{children}</section>;`,
    '@/components/PhotoProcessing': `export const PhotoProcessing=()=> <span>사진 정리 중</span>;`,
    '@/components/AuthPhoto': `export const AuthPhoto=({children,alt=''})=><div aria-label={alt}>{children}</div>;`,
    '@/components/Dock': `export const Dock=({children})=><div>{children}</div>; export const PrimaryButton=({children})=><button>{children}</button>; export const SubButton=({children})=><button>{children}</button>; export const BackRow=({children})=><div>{children}</div>;`,
    '@/components/Icon': `export const Icon=()=>null;`,
    '@/components/Sheet': `export const Sheet=({children})=><div>{children}</div>;`,
    '@/components/Toast': `export const useToast=()=>()=>{};`,
    '@/features/notes/compose/FaceSheet': `export const FaceSheet=()=>null;`,
    '@/components/QueryState': `export const QueryErrorInline=({text})=><p>{text}</p>;`,
    '@/features/notes/compose/useConfirmedCover': `export const useConfirmedCover=()=>null;`,
  });
  globalThis.photoStatus = 'failed';
  let html = renderPhotoPage();
  assert.match(html, /정리 못함/);
  assert.match(html, /정리하지 못한 사진이 1장 있어요/);
  assert.doesNotMatch(html, /사진 정리 중/);
  html = renderPhotosCard();
  assert.match(html, /정리 못함/);
  assert.doesNotMatch(html, /대표 사진으로 고르기/);
  globalThis.photoStatus = 'processing';
  html = renderPhotoPage();
  assert.match(html, /사진 정리 중/);
  assert.doesNotMatch(html, /정리 못함/);
  delete globalThis.photoStatus;
});
