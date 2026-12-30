import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

// 실제 화면/입력 handler와 기존 dirty guard를 함께 실행해요.
// 각 부품의 hook 상태를 유지하고, 입력 잠금은 브라우저처럼 적용해요.
const { ConsultV2, hasDirtyDraft, clearTrackedDrafts, trackDraftField } = await fixture(`
  export { ConsultV2 } from '@/v2/live/ConsultV2';
  export { hasDirtyDraft, clearTrackedDrafts, trackDraftField } from '@/lib/draftGuard';
`, {
  react: `export * from 'react';
    export const useState = initial => {
      const h = globalThis.saveFlow.hooks, i = h.index++;
      if (!(i in h.values)) h.values[i] = typeof initial === 'function' ? initial() : initial;
      return [h.values[i], v => h.values[i] = typeof v === 'function' ? v(h.values[i]) : v];
    };
    export const useRef = current => useState(() => ({ current }))[0];
    export const useEffect = () => {};
    export const useCallback = fn => fn;`,
  'react-router': `export const useParams = () => ({requestId:'r1'});
    export const useLocation = () => ({state:null});
    export const Link = ({to,children}) => <a href={to}>{children}</a>;`,
  '@tanstack/react-query': 'export const useQueryClient = () => ({}); export const useQueries = () => [];',
  '@/api/consult': `export const useConsult = () => ({data:globalThis.saveFlow.detail});
    export const useConsultNote = () => ({data:globalThis.saveFlow.note});
    export const useEditNote = () => globalThis.saveFlow.mutation;
    export const useConsults = () => ({items:[]});
    export const useUploadRecording = () => ({}), useConsultCancel=useUploadRecording,
      useConsultJoin=useUploadRecording, useConsultMode=useUploadRecording, useRecordingStatus=useUploadRecording;
    export const recordingFailure = () => '', askMedia=()=>{}, jitsiRoomUrl=v=>v;`,
  '@/api/requests': 'export const useConsultDelay = () => ({});',
  '@/api/notifications': 'export const useNotifications = () => ({data:{items:[]}});',
  '@/components/Brand': 'export const SymbolMark = () => null;',
  '@/v2/live/ListRow': 'export const ListRow = () => null;',
  '@/v2/live/Preparation': 'export const Preparation = () => null;',
  '@/components/useSheetBack': 'export const useSheetBack = () => {};',
  '@/v2/live/callRecording': 'export const clearRecording=()=>{}, savedRecording=()=>Promise.resolve(null), useCallRecorder=()=>({});',
});

const text = n => n == null || typeof n === 'boolean' ? '' : typeof n !== 'object' ? String(n) : Array.isArray(n) ? n.map(text).join('') : text(n.props?.children);
const initialContent = () => ({summary:'[TEST] 처음 요약',parent_concerns:['[TEST] 처음 걱정'],agreed_actions:[{what:'[TEST] 같이 읽기',who:'선생님',when:'내일'}],sensitive_mentions:[],follow_up_date:'2027-01-04'});
function mount() {
  clearTrackedDrafts();
  const s = globalThis.saveFlow = {
    frames:new Map(), fields:new Map(),
    detail:{request:{id:'r1',title:'[TEST] 상담',status:'completed',is_closed:true,child_name:'가상아이'},consultation:{booking:{id:'b1',mode:'in_person',period:{start:'2020-01-01T01:00:00Z',end:'2020-01-01T02:00:00Z'}}}},
    note:{id:'note1',booking_id:'b1',status:'draft',content:initialContent(),ai_original:null},
    mutation:{isPending:false,isSuccess:false,isError:false,mutate(v, handlers){s.sent=structuredClone(v);s.handlers=handlers;this.isPending=true;this.isSuccess=false;this.isError=false;}},
  };
  return s;
}
function render() {
  const s=globalThis.saveFlow, all=[];
  for (const field of s.fields.values()) field.isConnected=false;
  function expand(n,path='root',locked=false) {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) return n.forEach((x,i)=>expand(x,`${path}.${i}`,locked));
    if (typeof n.type === 'function') {
      const frame=s.frames.get(path)??{values:[]}; frame.index=0;s.frames.set(path,frame);s.hooks=frame;
      return expand(n.type(n.props),`${path}/view`,locked);
    }
    const disabled=locked||!!n.props?.disabled;
    const entry={...n,locked:disabled,path};all.push(entry);
    if (['input','textarea'].includes(n.type)) {
      let field=s.fields.get(path);
      if (!field) {field={value:n.props.value,matches:()=>n.type==='textarea'||!n.props.type,closest:()=>null};s.fields.set(path,field);}
      field.isConnected=true;field.value=n.props.value;entry.field=field;
    }
    expand(n.props?.children,`${path}/children`,disabled);
  }
  expand({type:ConsultV2,props:{}});
  return all;
}
const button = (all,label) => all.find(n=>n.type==='button'&&text(n)===label);
const fields = () => render().filter(n=>['textarea','input'].includes(n.type));
function type(index,value) {
  const n=fields()[index];trackDraftField(n.field);
  if (!n.locked&&!n.props.readOnly) {n.field.value=value;n.props.onChange({target:{value}});}
  render();
}
function click(label) {const n=button(render(),label);assert.ok(n,`단추: ${label}`);if(!n.locked)n.props.onClick();render();}
function finish(ok) {
  const s=globalThis.saveFlow;s.mutation.isPending=false;
  if(ok) {
    // useEditNote가 먼저 query cache를 갱신한 다음 화면의 onSuccess를 실행해요.
    s.note={...s.note,content:structuredClone(s.sent.content),status:s.sent.confirm?'confirmed':'draft'};
    s.mutation.isSuccess=true;s.mutation.data=s.note;render();s.handlers.onSuccess(s.note);
  } else {s.mutation.isError=true;s.mutation.error=new Error('[TEST] 저장 실패');}
  return render();
}

for(const label of ['저장','확정']) {
  test(`[TEST] ${label}: 지연 응답 중 더 쓰기/행 추가·삭제 뒤 성공해도 저장되지 않은 글을 saved로 만들지 않아요`,()=>{
    const s=mount();type(0,'[TEST] 보낼 요약');type(1,'[TEST] 보낼 걱정');click(label);
    assert.equal(s.sent.confirm,label==='확정');
    const before=fields().map(n=>n.props.value);
    for(let i=0;i<before.length;i++)type(i,i===before.length-1?'2027-02-01':`[TEST] 응답 전 추가 ${i}`);
    click('한 줄 더하기');click('지우기');
    const after=fields().map(n=>n.props.value);
    finish(true);
    assert.ok(after[0]===s.sent.content.summary || hasDirtyDraft(), '보내지 않은 추가 요약이 남았다면 다른 메뉴로 나갈 때 반드시 물어야 해요');
    assert.deepEqual(after,before,'응답이 오기 전 기록의 모든 칸과 행은 그대로여야 해요');
    assert.equal(hasDirtyDraft(),false,'실제로 보낸 기록만 저장 기준이 돼요');
    if(label==='저장') {
      assert.equal(fields()[0].props.value,s.sent.content.summary,'cache/props 갱신 뒤에도 보낸 글을 유지해요');
      type(0,'[TEST] 성공 후 새로 편집');
      assert.equal(hasDirtyDraft(),true,'성공 후 새 편집은 다른 메뉴로 나갈 때 물어야 해요');
    }
  });
  test(`[TEST] ${label}: 실패하면 글/이탈 경고가 남고 다시 편집해서 재시도할 수 있어요`,()=>{
    const s=mount();type(0,'[TEST] 실패해도 남을 글');click(label);finish(false);
    assert.match(text({props:{children:render()}}),/저장하지 못했어요/);
    assert.equal(fields()[0].props.value,'[TEST] 실패해도 남을 글');
    assert.equal(hasDirtyDraft(),true);
    type(0,'[TEST] 다시 편집한 글');click(label);
    assert.equal(s.sent.content.summary,'[TEST] 다시 편집한 글');finish(true);
    assert.equal(hasDirtyDraft(),false);
  });
}
