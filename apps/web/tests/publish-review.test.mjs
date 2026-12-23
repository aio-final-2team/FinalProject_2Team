import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 공개 거절의 얼굴 수를 보여 주고 기존 아이 지정으로 확인한 뒤 다시 골라요', async () => {
  const { renderPage, ApiError } = await fixture(`import {PhotoPage} from '@/features/notes/photos/PhotoPage';
    import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
    export {ApiError} from '@/api/client';
    export function renderPage() {let tree;function Capture(){tree=PhotoPage();return null;}
      renderToStaticMarkup(<MemoryRouter initialEntries={['/?send=1']}><Capture/></MemoryRouter>);return tree;}`, {
    react: `export * from 'react';
      export const useRef = () => ({current:false});
      export function useState(initial) {const s=globalThis.publishFlow,i=s.index++;
        if(!(i in s.states)) s.states[i]=typeof initial==='function'?initial():initial;
        return [s.states[i],v=>{s.states[i]=typeof v==='function'?v(s.states[i]):v;}];}`,
    '@/api/classPhotos': `export const useClassPhotos=()=>({day:{data:globalThis.publishFlow.day},upload:{},
      publish:{mutate:(ids,callbacks)=>{globalThis.publishFlow.request={ids,callbacks};}},
      assign:{mutate:(value,callbacks)=>{globalThis.publishFlow.assigned=value;callbacks.onSuccess();}}});`,
    '@/api/notes': `export const useChildren=()=>({data:[{id:'kid',display_name:'아이'},{id:'other',display_name:'다른 아이'}]});
      export const useNotes=()=>({data:[{status:'sent'}]});`,
    '@/app/session': `export const useSession=()=>({user:{classroom_ids:['class']}});`,
    '@/components/ScreenTop': `export const ScreenTop=()=>null;`,
    '@/components/AiNote': `export const AiLine=()=>null; export const CheckLine=()=>null;`,
    '@/features/notes/compose/ui': `export const AddPhotoTile=()=>null,InlineAction=()=>null;`,
    '@/components/AuthPhoto': `export const AuthPhoto=()=>null;`,
    '@/components/Dock': `export const Dock=()=>null,PrimaryButton=()=>null,SubButton=()=>null,BackRow=()=>null;`,
    '@/components/Icon': `export const Icon=()=>null;`,
    '@/components/Sheet': `export const Sheet=()=>null;`,
    '@/components/Toast': `export const useToast=()=>()=>{};`,
    '@/features/notes/compose/FaceSheet': `export const FaceSheet=()=>null;`,
  });
  const face = (id, child_id='kid') => ({id,child_id,decision:'auto',candidates:[],box:[]});
  globalThis.publishFlow = {index:0,states:[],day:{items:[
    {id:'safe',status:'ready',faces:[face('safe-face')]},
    {id:'unsafe',status:'ready',faces:[face('first'),face('second','other')]},
  ],review:[],children:[]}};
  const nodes = node => !node || typeof node !== 'object' || node.props?.open === false ? []
    : [node,...[node.props?.children].flat(Infinity).flatMap(nodes)];
  const text = node => typeof node === 'string' || typeof node === 'number' ? String(node)
    : node?.props ? [node.props.children].flat(Infinity).map(text).join('') : '';
  const render = () => {globalThis.publishFlow.index=0;return nodes(renderPage());};
  const click = label => {
    const button=render().find(n=>n.props?.onClick && (n.props['aria-label']===label || text(n)===label));
    assert.ok(button,label);button.props.onClick();
  };
  try {
    const choices=render().filter(n=>n.props?.['aria-label']==='보낼 사진으로 고르기');
    choices.forEach(n=>n.props.onClick());
    click('2장 가정에 보내기');
    render().find(n=>n.type==='input' && n.props.type==='checkbox').props.onChange({target:{checked:true}});
    click('2장 보내기');
    const request=globalThis.publishFlow.request;
    assert.deepEqual(request.ids,['safe','unsafe']);
    request.callbacks.onError(new ApiError(409,'사진 속 아이를 먼저 확인해 주세요.','INVALID_TRANSITION',
      {faces:[{photo_id:'unsafe',face_id:'first'},{photo_id:'unsafe',face_id:'second'}]}));
    request.callbacks.onSettled();
    assert.ok(render().some(n=>text(n)==='확인할 얼굴 2 · 확인하기'));
    assert.ok(render().some(n=>text(n)==='1장 가정에 보내기'));
    click('확인할 얼굴 2 · 확인하기');
    const picker=render().find(n=>n.props?.['aria-label']==='얼굴 1 다른 아이로 정하기');
    assert.ok(picker);picker.props.onChange({target:{value:'kid'}});
    assert.deepEqual(globalThis.publishFlow.assigned,{photo:'unsafe',face:'first',child:'kid'});
    assert.ok(render().some(n=>text(n)==='확인할 얼굴 1 · 확인하기'));
  } finally {delete globalThis.publishFlow;}
});
