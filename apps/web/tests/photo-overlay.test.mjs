import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fixture, shells} from './render.mjs';
test('사진 파일 오류가 있으면 정리 중 표시를 겹쳐 그리지 않아요', async () => {
  const mocks = {...shells,
    '@/api/feed': 'export const usePhotoUrl = () => ({isError:globalThis.photoError,data:globalThis.photoError ? null : "photo.jpg"});',
    '@/api/classPhotos': 'export const useClassPhotos = () => ({day:{data:{items:[{id:"a",status:"processing",faces:[]}],review:[]}}});',
    '@/features/notes/compose/QueryErrorInline': 'export const QueryErrorInline = () => null;',
    '@/features/notes/compose/FaceSheet': 'export const FaceSheet = () => null;',
    '@/components/Sheet': 'export const Sheet = () => null;',
    '@/components/Button': 'export const Button = ({children}) => <button>{children}</button>;',
  };
  delete mocks['@/components/AuthPhoto'];
  const {render} = await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
    import {PhotosCard} from '@/features/notes/compose/PhotosCard';
    export const render = (error) => {globalThis.photoError = error; return renderToStaticMarkup(<MemoryRouter><PhotosCard cid="c" date="d" picked={[]} onPick={()=>{}}/></MemoryRouter>);};`, mocks);
  const tile = html => html.slice(html.indexOf('<ul'), html.indexOf('</ul>'));
  assert.match(tile(render(true)), /사진을 불러오지 못했어요/);
  assert.doesNotMatch(tile(render(true)), />정리 중</);
  assert.match(tile(render(false)), />정리 중</);
});
