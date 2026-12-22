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
    '@/components/AiNote': `export const AiLine=({children})=><p>{children}</p>;`,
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
