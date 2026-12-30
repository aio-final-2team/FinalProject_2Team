import {test} from 'node:test';
import assert from 'node:assert/strict';
import {renderToStaticMarkup} from 'react-dom/server';
import {fixture} from './render.mjs';

test('시작일을 고르기 전에는 올리기를 막고 안내해요', async () => {
  const {html} = await fixture(`
    import {renderToStaticMarkup} from 'react-dom/server';
    import {UploadSheet} from '@/features/teacher/UploadSheet';
    export const html = renderToStaticMarkup(<UploadSheet open onClose={()=>{}}/>);
  `, {
    '@/api/documents': `export const DOC_FILE_RE=/\\.pdf$/; export const DOC_FILE_TYPES='.pdf';
      export const DOC_FILE_HINT='자료 파일'; export const DOC_IMAGE_RE=/\\.jpg$/; export const fitDocument=async(f)=>f;
      export const DOC_TYPE_LABEL={notice:'가정통신문',menu:'식단표',schedule:'일정',policy:'운영 규정'};
      export const MAX_DOC_BYTES=2000000; export const VISIBILITY_LABEL={all:'모두'};
      export const useUploadDocument=()=>({mutate(){},isPending:false});`,
    '@/api/client': `export class ApiError extends Error {}`,
    '@/components/Dock': `export const PrimaryButton=({children,disabled})=><button disabled={disabled}>{children}</button>;
      export const SubButton=({children})=><button>{children}</button>;`,
    '@/components/Sheet': `export const Sheet=({children})=><section>{children}</section>;`,
    '@/components/MenuReview': 'export const MenuReview = () => null;',
    '@/components/DocConflicts': 'export const DocConflicts = () => null;', '@/components/ReadingReview': 'export const ReadingReview = () => null;', '@/components/EventReview': 'export const EventReview = () => null;',
    '@/components/Toast': `export const useToast=()=>()=>{};`,
    '@/domain/notes': `export const dateLabel=(d)=>d; export const todayKST=()=> '2026-12-28';`,
  });
  assert.match(html, /<button[^>]*disabled=""[^>]*>올리기<\/button>/);
  assert.match(html, /언제부터 쓸 자료인지 골라 주세요/);
  assert.match(html, /적용 시작일은 자료를 쓸 날짜예요. 공개 예약이 아니에요/);
  assert.match(html, /올리면 고른 공개 범위에 바로 보여요/);
});
