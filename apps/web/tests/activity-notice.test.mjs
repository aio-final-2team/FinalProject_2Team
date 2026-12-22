import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture, shells } from './render.mjs';

test('사진 후보의 확인 안내를 카드에만 보여요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { PickCard } from '@/features/notes/compose/PickCard';
    export const render = (check_note) => renderToStaticMarkup(<PickCard cid="c" date="2026-12-21" cands={[{title:'그림',text:'그림을 그렸어요.',sources:['photo'],confirmed:false,photo_ids:[],check_note}]} initial={[]} onConfirm={()=>{}} onBack={()=>{}}/>);
  `, { ...shells, '@/api/classPhotos': 'export const useClassPhotos = () => ({day:{}});',
    '@/features/notes/compose/ui': 'export const StepCard = ({children}) => <section>{children}</section>;' });
  assert.match(render('실제로 한 활동인지 확인해 주세요.'), /실제로 한 활동인지 확인해 주세요\./);
  assert.doesNotMatch(render(null), /실제로 한 활동인지/);
});
