import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture, shells } from './render.mjs';
test('확인할 얼굴이 남은 사진은 대표로 고르지 않고 확인 칩을 보여요', async () => {
  const { render } = await fixture(`import {renderToStaticMarkup} from 'react-dom/server';
    import {MemoryRouter} from 'react-router'; import {PhotosCard} from '@/features/notes/compose/PhotosCard';
    export const render = () => renderToStaticMarkup(<MemoryRouter><PhotosCard cid="c" date="d" picked={[]} onPick={()=>{}} onCover={()=>{}}/></MemoryRouter>);`, {
    ...shells, '@/features/notes/compose/QueryErrorInline': 'export const QueryErrorInline = () => null;',
    '@/api/classPhotos': `export const useClassPhotos = () => ({day:{data:{items:[{id:'a',status:'ready',faces:[]},{id:'b',status:'published',faces:[]}],review:[{photo_id:'a',decision:'ambiguous'}]}}});`,
    '@/components/Sheet': 'export const Sheet = () => null;',
    '@/features/notes/compose/FaceSheet': 'export const FaceSheet = () => null;',
  });
  const html = render();
  assert.equal((html.match(/aria-label="대표 사진으로 고르기"/g) ?? []).length, 1);
  assert.match(html, /확인할 얼굴 1/);
});
