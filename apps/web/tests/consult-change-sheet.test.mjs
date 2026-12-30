import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
const {ConsultRoomV2}=await fixture(`export {ConsultRoomV2} from '@/v2/parent/ConsultRoomV2';`,{
  react:`export * from 'react'; export const useState=v=>[typeof v==='function'?v():typeof v==='boolean'?globalThis.changeOpen:v,()=>{}],useEffect=()=>{};`,
  'react-router':`export const useParams=()=>({requestId:'r'}),useNavigate=()=>()=>{},Link=()=>null;`,
  '@tanstack/react-query':`export const useQuery=()=>({}),useMutation=()=>({}),useQueryClient=()=>({});`,
  '@/api/requests':`export const useRequest=()=>({data:globalThis.bookingDetail});`,
  '@/api/consult':`export const useConsultCancel=()=>({}),askMedia=()=>{},jitsiRoomUrl=x=>x;`,
  '@/components/useSheetBack':`export const useSheetBack=()=>{};`,
  '@/v2/parent/ParentV2Layout':`export const BackTop=()=>null,Ic={},useBackTo=()=>({});`,
  '@/v2/parent/Todo':`export const useKidPrefix=()=>()=>'';`,
});
const nodes=n=>!n||typeof n!=='object'?[]:[n,...[n.props?.children].flat(Infinity).flatMap(nodes)];
test('[TEST] 상담 시작 시각을 새로 읽어도 열린 변경 시트를 유지해 충돌 이유를 보여요',()=>{
  globalThis.changeOpen=true;
  const now=Date.now();
  globalThis.bookingDetail={request:{id:'r',title:'[TEST] 상담',status:'sent_or_booked'},consultation:{booking:{id:'b',mode:'in_person',period:{start:new Date(now-60000).toISOString(),end:new Date(now+1800000).toISOString()}}}};
  const screen=ConsultRoomV2();
  const room=screen.type(screen.props);
  const link=nodes(room).find(n=>n.type?.name==='ChangeLink');
  assert.ok(link,'시작 시각이 지났다는 이유로 열린 시트가 사라지면 오류도 사라져요');
  const sheet=link.type(link.props);
  assert.ok(nodes(sheet).some(n=>n.type?.name==='ChangeSheet'));
  globalThis.changeOpen=false;
  assert.equal(link.props.canChange,false);
  const closed=nodes(link.type(link.props));
  assert.equal(closed.some(n=>n.type?.name==='ChangeSheet'),false,'닫은 시트는 다시 열지 않아요');
  assert.equal(closed.some(n=>n.type==='button'),false,'이미 시작한 상담의 변경 단추는 없어요');
});
