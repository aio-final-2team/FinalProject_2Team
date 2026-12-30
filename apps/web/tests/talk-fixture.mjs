import {fixture} from './render.mjs';
export const stateMock = `export * from 'react'; export const useEffect=()=>{};
export function useState(initial){const s=globalThis.talk,i=s.index++;if(!(i in s.states))s.states[i]=typeof initial==='function'?initial():initial;
return [s.states[i],v=>s.states[i]=typeof v==='function'?v(s.states[i]):v];}`;
export const nodes = n => n && typeof n==='object' ? [n,...[n.props?.children].flat(Infinity).flatMap(nodes)] : [];
export const text = n => typeof n==='string'||typeof n==='number' ? String(n) : [n?.props?.children].flat(Infinity).map(x=>x===undefined? '':text(x)).join('');
export const requestScreen = () => fixture(`export {RequestThread} from '@/features/parent/RequestDetailPage';`, {
  '@/api/requests': `export const useRequest=()=>({data:globalThis.talk.detail});
    export const useCancelRequest=()=>({}),useConfirmRequest=useCancelRequest,usePatchCare=useCancelRequest,usePostMessage=useCancelRequest;
    export const TYPE_LABEL={inquiry:'문의',complaint:'민원',consultation:'상담'};export const reqTitle=v=>v;export const slotLabel=()=>'';`,
  '@/components/Icon':'export const Icon=()=>null;',
  '@/components/Dock':'export const PrimaryButton=()=>null;',
  '@/v2/parent/OrgCall': 'export const OrgCallCard=()=>null;',
  '@/api/account': 'export const RELATION_LABEL={};',
  '@/api/staff': 'export const kstDate=()=>"2026-12-30";',
  '@/features/parent/MemoryCandidates':'export const MemoryCandidates=()=>null;',
  '@/features/parent/ConsultSlots':'export const ConsultSlots=()=>null;',
  '@/features/parent/chat': 'export const BuddyLine=({children})=><div>{children}</div>;export const BuddyThinking=()=>null,Decide=BuddyLine,Mine=BuddyLine,Quick=()=>null,RequestsTabLink=()=>null;',
  '@/v2/parent/careDays': 'export const useClosedName=()=>({}),ClosedNote=()=>null,DayInput=()=>null;',
  '@/v2/parent/BuddyFound': 'export const dayName=v=>v;',
  '@/components/ScreenTop': 'export const ScreenTop=()=>null;',
  '@/components/QueryState': 'export const QueryState=({children})=><>{children}</>;',
});
