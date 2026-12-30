import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { render } = await fixture(`
 import { renderToStaticMarkup } from 'react-dom/server';
 import { FaceStatusV2 } from '@/v2/live/FaceStatusV2';
 export const render=()=>renderToStaticMarkup(<FaceStatusV2/>);
`, {
 'react-router': 'export const Link=({children})=><a>{children}</a>;',
 '@/api/client': 'export class ApiError extends Error {}',
 '@/api/consult': 'export const useFaceEnrollments=()=>({isSuccess:true,data:[{child_id:"kid",display_name:"하늘",status:"none"}]});',
 '@/v2/live/media': 'export const useClassId=()=>"class"; export const useKids=()=>({data:[{id:"kid",profile_photo:{file_url:"profile"}}]}); export const Face=()=> <img alt="프로필"/>;',
 '@/v2/live/OnState': 'export const OnLine=()=>null; export const OnState=OnLine; export const LoadFail=OnLine;',
});
test('[TEST] 등록용 원본과 아이 프로필을 구별해 안내해요',()=>{
 assert.match(render(),/아이 옆 사진은 프로필 사진이에요/);
 assert.match(render(),/얼굴 등록용 원본은 보여 드리지 않아요/);
});
