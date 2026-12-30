import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { draw }=await fixture(`
 import {renderToStaticMarkup} from 'react-dom/server';
 import All from '@/v2/screens/V2T22All';
 export const draw=q=>{globalThis.query=q;return renderToStaticMarkup(<All/>);};
`,{
 react: 'export const Fragment=Symbol.for("react.fragment"); export const useState=()=>[globalThis.query,()=>{}];',
 'react-router': 'export const Link=({to,children})=><a href={to}>{children}</a>; export const useNavigate=()=>()=>{};',
 '@/app/session':'export const useSession=()=>({});',
 '@/v2/live/ThemeRow':'export const ThemeRow=()=>null;',
 '@/v2/live/HomeParts':'export const AddButton=()=>null;',
});
test('[TEST] 관찰·기록으로 찾아 기존 기록 창을 열 수 있어요',()=>{
 for(const q of ['관찰','기록']) assert.match(draw(q),/href="\/teacher\/records"/);
});
