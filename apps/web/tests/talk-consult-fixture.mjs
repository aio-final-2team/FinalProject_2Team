import {fixture} from './render.mjs';
import {stateMock} from './talk-fixture.mjs';
export const consultScreen = () => fixture(`export {ConsultsV2,ConsultV2} from '@/v2/live/ConsultV2';export {ApiError} from '@/api/client';`,{
  react:stateMock,
  '@tanstack/react-query':`export const useQueryClient=()=>({});export const useQueries=({queries})=>{globalThis.talk.queries=queries;return queries.map(q=>({data:globalThis.talk.notes?.[q.queryKey[1]]}));};`,
  '@/v2/live/ListRow':'export const ListRow=()=>null;',
  '@/api/consult':`export const useConsults=()=>globalThis.talk.list,useConsult=()=>({data:globalThis.talk.detail});
    export const useConsultNote=()=>({isError:true,error:new globalThis.talk.ApiError(globalThis.talk.status,'권한 없음'),refetch(){}});
    export const useUploadRecording=()=>({}),useConsultDelay=useUploadRecording,useConsultCancel=useUploadRecording,useConsultJoin=useUploadRecording,useConsultMode=useUploadRecording,useEditNote=useUploadRecording,useRecordingStatus=useUploadRecording;
    export const recordingFailure=()=>'',askMedia=()=>{},jitsiRoomUrl=v=>v;`,
  '@/api/notifications':'export const useNotifications=()=>({data:{items:[]}});',
  '@/api/requests':'export const useConsultDelay=()=>({});',
  '@/components/Brand':'export const SymbolMark=()=>null;',
  '@/v2/live/Icons':'export const Back=()=>null,Chev=Back;',
  '@/v2/live/Preparation':'export const Preparation=()=>null;',
  '@/components/useSheetBack':'export const useSheetBack=()=>{};',
  '@/v2/live/callRecording':'export const clearRecording=()=>{},savedRecording=()=>Promise.resolve(null),useCallRecorder=()=>({});',
});
