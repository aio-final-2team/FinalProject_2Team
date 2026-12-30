import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { default: Buddy, ApiError } = await fixture(`export { default } from '@/v2/parent/BuddyV2'; export {ApiError} from '@/api/client';`, {
  react: `export * from 'react'; export const useState = v => globalThis.hooks.state(v), useRef = v => globalThis.hooks.ref(v), useEffect = () => {}, useLayoutEffect = () => {}, useMemo = f => f();`,
  '@tanstack/react-query': 'export const useQuery = () => ({}), useMutation = () => ({}), useQueryClient = () => ({ getQueryData: () => undefined });',
  'react-router': 'export const useSearchParams = () => [new URLSearchParams(globalThis.params)];',
  '@/api/client': 'export class ApiError extends Error {constructor(status,message,code,details){super(message);Object.assign(this,{status,code,details});}}; export const api = () => Promise.resolve(globalThis.plan);',
  '@/api/notes': 'export const useNoteReply = () => ({});',
  '@/api/requests': `export const TYPE_LABEL = {}, useMyRequests = () => ({}), usePickupGuardians = () => ({data:globalThis.guardians ?? []}), useCreateRequest = () => ({mutate: (v, callbacks) => {globalThis.created.push(v); globalThis.sendCallbacks = callbacks;}}); export const addToSent = () => {};`,
  '@/api/staff': 'export const kstDate = () => "2026-12-30";',
  '@/features/parent/RequestDetailPage': 'export const RequestThread = () => null;',
  '@/v2/parent/data': 'export const useChild = () => ({child:{id:"c",display_name:"나래"},kids:[]}), useNotesOn = () => ({}), md = x => x, ro = x => x, isOpen = () => true, BUDDY = "";',
  '@/v2/parent/BuddyFound': 'export const dayFull = x => x, dayName = x => x, spans = x => x.join(), Found = () => null, remainingLine = () => "";',
  '@/v2/parent/careDays': `export const readDays = async (...a) => {globalThis.reads.push(a); return globalThis.readResult;}, daysOf = w => w.dates ?? (w.date ? [w.date] : w.unclear ? [] : ["2026-12-30"]), whenOf = x => ({date:x.date}), changedLine = () => "날짜 확인", DayPick = () => null, ClosedNote = () => null;`,
  '@/v2/parent/ParentV2Layout': 'export const Ic = {};',
  '@/v2/parent/OrgCall': 'export const OrgCallCard = () => null;',
  '@/v2/parent/Todo': 'export const statusKind = () => "on";',
});
const nodes = e => !e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)];
const find = (e, pred) => nodes(e).find(pred);
const button = (e, text) => find(e, n => n.type === 'button' && (n.props.children === text || (text === '보내기' && n.props.children === '선생님께 보내기')));
function runner(Component, props = {}) {
  const slots = []; let index;
  return () => { index = 0; globalThis.hooks = {
    state(v) { const n = index++; if (!(n in slots)) slots[n] = typeof v === 'function' ? v() : v; return [slots[n], x => {slots[n] = typeof x === 'function' ? x(slots[n]) : x;}]; },
    ref(v) { const n = index++; return slots[n] ??= {current:v}; },
  }; return Component(props); };
}
const tick = async () => { for (let i=0;i<8;i++) await Promise.resolve(); };
const draftNode = e => find(e, n => n.props?.onCare && n.props?.onSent);
const draft = p => { globalThis.params = '?type=medication&form=1'; const n = draftNode(runner(Buddy)()); return runner(n.type, {...n.props,...p}); };
test('[TEST] 고른 투약도 카드 전에 AI로 읽어요', async () => {
  globalThis.window = {setTimeout: f => f()}; globalThis.params = '?type=medication'; globalThis.reads = [];
  globalThis.readResult = {when:{date:null},care:{medication_name:'해열제',medication_dose:'15ml',medication_time:'12시 30분'}};
  const render = runner(Buddy); let tree = render();
  find(tree,n => n.type === 'input').props.onChange({target:{value:'해열제, 15ml, 12시 30분'}});
  find(render(), n => n.type === 'form').props.onSubmit({preventDefault(){}}); await tick(); tree = render();
  assert.equal(globalThis.reads.length,1); assert.deepEqual(draftNode(tree).props.fill, globalThis.readResult.care);
});
test('[TEST] 카드에는 종류가 없고 취소하면 전송하지 않아요', () => {
  globalThis.created = []; const render = draft({kind:'inquiry',body:'그대로 전해 주세요',pick:true,onCancel:() => globalThis.cancelled = true}); const tree = render();
  assert.equal(find(tree,n => n.props?.['aria-label'] === '요청 종류'), undefined);
  assert.equal(find(tree,n => n.type === 'dt' && n.props.children === '종류'),undefined);
  button(tree,'취소하기').props.onClick(); assert.equal(globalThis.cancelled,true); assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 취소한 카드 자리에 보내지 않았다는 말을 남겨요', () => {
  globalThis.params='?type=medication&form=1';globalThis.created=[];
  const render=runner(Buddy);
  draftNode(render()).props.onCancel();
  assert.equal(draftNode(render()),undefined);
  assert.ok(find(render(),n=>n.props?.children==='보내지 않았어요. 다시 말씀해 주시면 정리해 드릴게요.'));
  assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 접수 실패 뒤 고친 글과 약의 양을 보존하고 그 자리에서 다시 보내요', async () => {
  globalThis.created=[];
  const render=draft({kind:'medication',body:'해열제 15ml 부탁해요',date:null,parsed:true});
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'해열제 15ml 부탁해요. 잘 부탁드려요'}});
  find(render(),n=>n.props?.['aria-label']==='양').props.onChange({target:{value:'10ml'}});
  globalThis.readResult={when:{date:null},care:{medication_name:'해열제',medication_dose:'15ml'}};
  await button(render(),'보내기').props.onClick();await tick();
  await button(render(),'보내기').props.onClick();await tick();
  globalThis.sendCallbacks.onError(new Error('offline'));
  assert.equal(find(render(),n=>n.type==='textarea').props.value,'해열제 15ml 부탁해요. 잘 부탁드려요');
  assert.equal(find(render(),n=>n.props?.['aria-label']==='양').props.value,'10ml');
  assert.ok(find(render(),n=>n.props?.role==='alert'));
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created.length,2);
  assert.deepEqual(globalThis.created[1],globalThis.created[0]);
});
test('[TEST] 고친 글은 채운 칸을 다시 보여 주고 손으로 고친 양을 그대로 접수해요', async () => {
  globalThis.created = []; globalThis.reads = []; globalThis.readResult = {when:{date:null},care:{medication_name:'해열제',medication_dose:'15ml'}};
  const render = draft({kind:'medication',body:'약 부탁해요',date:null,fill:{}});
  find(render(),n => n.props?.['aria-label'] === '양').props.onChange({target:{value:'10ml'}});
  find(render(),n => n.type === 'textarea').props.onChange({target:{value:'해열제 15ml 부탁해요'}});
  await button(render(),'보내기').props.onClick(); await tick(); assert.deepEqual(globalThis.created,[]);
  assert.equal(find(render(),n => n.props?.['aria-label'] === '약').props.value,'해열제');
  assert.equal(find(render(),n => n.props?.['aria-label'] === '양').props.value,'10ml');
  await button(render(),'보내기').props.onClick(); await tick();
  assert.equal(globalThis.created[0].medication_name,'해열제'); assert.equal(globalThis.created[0].medication_dose,'10ml');
});
test('[TEST] 하원도 먼저 읽고 AI 실패면 빈 칸으로 카드를 열어요', async () => {
  for (const got of [{when:{date:'2026-12-31'},care:{pickup_name:'김미영',pickup_relation:'할머니',pickup_time:'16:30'}}, null]) {
    globalThis.params='?type=pickup';globalThis.reads=[];globalThis.readResult=got;
    const render=runner(Buddy);
    find(render(),n=>n.type==='input').props.onChange({target:{value:'내일 김미영 할머니가 16:30에 와요'}});
    find(render(),n=>n.type==='form').props.onSubmit({preventDefault(){}});await tick();
    const card=draftNode(render());assert.equal(globalThis.reads[0][1],'pickup');assert.equal(card.props.parsed,true);
    assert.deepEqual(card.props.fill,got?.care);assert.equal(card.props.date,got?.when.date);
  }
});
test('[TEST] 기다릴 때 표시하고 새로 시작한 대화에 늦은 카드를 섞지 않아요', async () => {
  globalThis.params='?type=medication';globalThis.reads=[];
  let resolve;globalThis.readResult=new Promise(r=>resolve=r);
  const render=runner(Buddy);
  find(render(),n=>n.type==='input').props.onChange({target:{value:'약 부탁해요'}});
  find(render(),n=>n.type==='form').props.onSubmit({preventDefault(){}});
  assert.ok(find(render(),n=>n.props?.['aria-label']==='입력 중'));
  button(render(),'다른 내용 새로 말하기').props.onClick();resolve({when:{date:null},care:{}});await tick();
  assert.equal(draftNode(render()),undefined);
});
test('[TEST] 급한 글은 한 번 읽은 뒤 바로 확인하고 투약 칸을 또 읽지 않아요', async () => {
  globalThis.params='';globalThis.reads=[];globalThis.created=[];
  globalThis.plan={source:'ai',look:[],risk_level:'urgent',send:{type:'medication',date:null,care:{}}};
  const render=runner(Buddy);
  find(render(),n=>n.type==='input').props.onChange({target:{value:'아이가 다쳤고 숨쉬기 힘들어요'}});
  find(render(),n=>n.type==='form').props.onSubmit({preventDefault(){}});await tick();
  const n=draftNode(render());assert.ok(n);
  const card=runner(n.type,n.props);await button(card(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.reads.length,0);assert.equal(globalThis.created.length,1);
});
test('[TEST] AI 실패로 연 투약 카드는 글을 남기고 전송 때 다시 읽지 않아요', async () => {
  globalThis.params='?type=medication';globalThis.reads=[];globalThis.readResult=null;globalThis.created=[];
  const render=runner(Buddy);
  find(render(),n=>n.type==='input').props.onChange({target:{value:'쓴 글 그대로 남아요'}});
  find(render(),n=>n.type==='form').props.onSubmit({preventDefault(){}});await tick();
  const n=draftNode(render()),card=runner(n.type,n.props);
  assert.equal(find(card(),n=>n.type==='textarea').props.value,'쓴 글 그대로 남아요');
  await button(card(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.reads.length,1);assert.deepEqual(globalThis.created,[]);
  find(card(),n=>n.type?.name==='DayPick').props.onPick('2027-01-08');
  await button(card(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created[0].body,'쓴 글 그대로 남아요');assert.equal(globalThis.created[0].care_date,'2027-01-08');
});
test('[TEST] 처음부터 새로 말하기가 있고 고른 여러 날짜도 그대로 접수해요', async () => {
  globalThis.params='';assert.ok(button(runner(Buddy)(),'다른 내용 새로 말하기'));
  globalThis.created=[];const render=draft({kind:'medication',body:'약 부탁해요',dates:['2026-12-30','2026-12-31'],parsed:true});
  await button(render(),'보내기').props.onClick();await tick();
  assert.deepEqual(globalThis.created[0].care_dates,['2026-12-30','2026-12-31']);
});
test('[TEST] 여러 약을 손으로 고친 뒤 글을 다시 읽어도 약 목록을 덮지 않아요', async () => {
  globalThis.created=[];globalThis.readResult={when:{date:null},meds:[{medication_name:'시럽'},{medication_name:'가루약'}]};
  const render=draft({kind:'medication',body:'시럽 가루약 부탁해요',date:null,meds:[{medication_name:'시럽'},{medication_name:'가루약'}]});
  find(render(),n=>Array.isArray(n.props?.meds)).props.onChange([{medication_name:'시럽',medication_dose:'10ml'},{medication_name:'가루약',medication_dose:'1봉'}]);
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'시럽 가루약 부탁해요. 글을 고쳤어요'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created.length,1,'다시 읽어도 손으로 확인한 약 목록이 그대로면 한 번에 보내요');
  assert.deepEqual(globalThis.created[0].medications,[{medication_name:'시럽',medication_dose:'10ml'},{medication_name:'가루약',medication_dose:'1봉'}]);
});
test('[TEST] 읽기 연결은 8초 한도이고 오류면 값을 만들지 않아요', async () => {
  const {readDays}=await fixture(`export {readDays} from '@/v2/parent/careDays';`, {
    '@/api/client':'export const api = async (url, options) => { globalThis.readOptions=options; if(globalThis.readFailure) throw new Error("timeout"); return globalThis.plan; };',
    '@/api/staff':'export const kstDate = () => "2026-12-30", calendarQuery = () => ({});',
    '@/v2/parent/BuddyFound':'export const dayName = x => x, spans = x => x.join();',
  });
  globalThis.readFailure=true;
  const timeout=AbortSignal.timeout;
  AbortSignal.timeout=ms => { globalThis.readTimeout=ms; return new AbortController().signal; };
  try { assert.equal(await readDays('c','medication','쓴 글'),null); } finally { AbortSignal.timeout=timeout; }
  assert.equal(globalThis.readTimeout,8000);
  const request=JSON.parse(globalThis.readOptions.body);
  assert.equal(request.chosen_type,'medication');assert.equal(request.text,'쓴 글');assert.ok(globalThis.readOptions.signal instanceof AbortSignal);
  globalThis.readFailure=false;globalThis.plan={source:'rule',send:null};
  assert.equal(await readDays('c','pickup','쓴 글'),null);
  globalThis.plan={source:'ai',risk_level:'urgent',send:{date:null,care:{medication_name:'해열제'}}};
  assert.deepEqual((await readDays('c','medication','해열제')).care,{medication_name:'해열제'});
  assert.equal((await readDays('c','medication','해열제')).urgent,true);
});


const pickupCard = () => {
  globalThis.created=[]; globalThis.reads=[];
  globalThis.guardians=[{id:'dad',display_name:'라온 보호자',relation:'father'},{id:'mom',display_name:'김엄마',relation:'mother'}];
  globalThis.readResult={when:{date:null},care:{pickup_relation:'엄마'}};
  const render=draft({kind:'pickup',body:'',date:undefined,parsed:false});
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'엄마 픽업 부탁드려용'}});
  return render;
};
test('[TEST] 원문 엄마와 등록 아빠가 다르면 답하기 전에는 반복 전송도 막아요', async t=>{
  t.after(()=>{globalThis.guardians=[];});
  const render=pickupCard(); button(render(),'라온 보호자 · 아빠').props.onClick();
  await button(render(),'보내기').props.onClick(); await tick();
  assert.ok(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'));
  assert.deepEqual(globalThis.created,[]);
  await button(render(),'보내기').props.onClick(); await tick();
  assert.deepEqual(globalThis.created,[]); assert.equal(globalThis.reads.length,1);
});
test('[TEST] 원문과 다르다고 물은 뒤 아빠 또는 엄마 답변의 등록 번호로 접수해요', async t=>{
  t.after(()=>{globalThis.guardians=[];});
  for(const [label,id,relation] of [['라온 보호자 · 아빠','dad','아빠'],['김엄마 · 엄마','mom','엄마']]){
    const render=pickupCard(); button(render(),'라온 보호자 · 아빠').props.onClick();
    await button(render(),'보내기').props.onClick(); await tick();
    const question=find(render(),n=>n.props?.['aria-label']==='누가 오시나요'); assert.ok(question);
    button(question,label).props.onClick();
    assert.equal(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'),undefined);
    await button(render(),'보내기').props.onClick(); await tick();
    assert.equal(globalThis.created.length,1);
    assert.equal(globalThis.created[0].pickup_guardian_id,id); assert.equal(globalThis.created[0].pickup_relation,relation);
    assert.equal(globalThis.created[0].body,'엄마 픽업 부탁드려용');
  }
});
test('[TEST] 원문의 엄마와 고른 엄마가 같으면 질문 없이 읽은 같은 카드로 보내요', async t=>{
  t.after(()=>{globalThis.guardians=[];});
  const render=pickupCard(); button(render(),'김엄마 · 엄마').props.onClick();
  await button(render(),'보내기').props.onClick(); await tick();
  assert.equal(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'),undefined);
  assert.equal(globalThis.created.length,1); assert.equal(globalThis.created[0].pickup_guardian_id,'mom');
});


test('[TEST] 다시 읽은 날짜·인계자·지난 시각 질문을 첫 누름에 함께 모아요', async t=>{
  const clock=Date.now;t.after(()=>{Date.now=clock;globalThis.guardians=[];});
  Date.now=()=>Date.parse('2026-12-30T18:00:00+09:00');
  globalThis.created=[];globalThis.reads=[];
  globalThis.guardians=[{id:'dad',display_name:'라온 보호자',relation:'father'}];
  globalThis.readResult={when:{date:'2026-12-30'},care:{pickup_relation:'엄마'}};
  const render=draft({kind:'pickup',body:'내일 부탁해요',date:'2026-12-31',fill:{}});
  button(render(),'라온 보호자 · 아빠').props.onClick();
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'오늘 엄마가 16:00에 와요'}});
  await button(render(),'보내기').props.onClick();await tick();
  const message=find(render(),n=>n.props?.role==='alert').props.children;
  assert.match(message,/날짜 확인/);assert.match(message,/누가 오시는지 골라 주세요/);assert.match(message,/벌써 지난 시각/);
  assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 재조회 뒤 같은 날짜·칸·쉬는 날 안내면 추가 누름 없이 보내요',async()=>{
  globalThis.created=[];globalThis.reads=[];
  globalThis.readResult={when:{date:'2026-12-31',closed:['2026-12-30']},care:{medication_name:'해열제',medication_dose:'5ml'}};
  const render=draft({kind:'medication',body:'해열제 5ml 부탁해요',date:'2026-12-31',closed:['2026-12-30'],fill:{medication_name:'해열제',medication_dose:'5ml'}});
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'해열제 5ml 부탁해요. 잘 부탁드려요'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.reads.length,1);assert.equal(globalThis.created.length,1);
  assert.equal(globalThis.created[0].care_date,'2026-12-31');assert.equal(globalThis.created[0].medication_dose,'5ml');
});
test('[TEST] 다시 읽어 비어 있던 양이 15ml로 바뀌면 먼저 보여 주고 다음 누름에 그 값을 보내요',async()=>{
  globalThis.created=[];globalThis.reads=[];
  globalThis.readResult={when:{date:null},care:{medication_name:'해열제',medication_dose:'15ml'}};
  const render=draft({kind:'medication',body:'해열제 5ml 부탁해요',date:null,fill:{medication_name:'해열제',medication_dose:'5ml'}});
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'해열제 15ml 부탁해요'}});
  assert.equal(find(render(),n=>n.props?.['aria-label']==='양').props.value,'');
  await button(render(),'보내기').props.onClick();await tick();
  assert.deepEqual(globalThis.created,[]);assert.equal(find(render(),n=>n.props?.['aria-label']==='양').props.value,'15ml');
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created.length,1);assert.equal(globalThis.created[0].medication_dose,'15ml');assert.equal(globalThis.reads.length,1);
});

test('[TEST] 1-A 종류를 먼저 고른 뒤 AI가 실패하면 오늘로 보내지 않고 날짜를 물어요', async () => {
  globalThis.window={setTimeout:f=>f()}; globalThis.params='?type=pickup'; globalThis.reads=[]; globalThis.readResult=null; globalThis.created=[];
  const render=runner(Buddy);
  find(render(),n=>n.type==='input').props.onChange({target:{value:'1월 8일 4시에 이모가 데리러 가요'}});
  find(render(),n=>n.type==='form').props.onSubmit({preventDefault(){}}); await tick();
  const n=draftNode(render()), card=runner(n.type,n.props);
  assert.equal(n.props.unclear,true);
  await button(card(),'보내기').props.onClick(); await tick();
  assert.deepEqual(globalThis.created,[]);
  assert.ok(find(card(),n=>String(n.props?.children).includes('언제 할 일인지 날짜를 골라 주세요.')));
});


test('[TEST] 날짜를 먼저 손으로 골라도 엄마 글과 아빠 선택을 읽고 물어요',async t=>{
  t.after(()=>{globalThis.guardians=[];});
  const render=pickupCard();
  find(render(),n=>n.type?.name==='DayPick').props.onPick('2027-01-08');
  button(render(),'라온 보호자 · 아빠').props.onClick();
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.reads.length,1);assert.deepEqual(globalThis.created,[]);
  const question=find(render(),n=>n.props?.['aria-label']==='누가 오시나요');assert.ok(question);
  button(question,'김엄마 · 엄마').props.onClick();
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created[0].pickup_guardian_id,'mom');assert.equal(globalThis.created[0].care_date,'2027-01-08');
});
test('[TEST] 아빠라고 답한 뒤 관계를 다시 고치면 옛 답으로 통과시키지 않아요',async t=>{
  t.after(()=>{globalThis.guardians=[];});
  const render=pickupCard();button(render(),'라온 보호자 · 아빠').props.onClick();
  await button(render(),'보내기').props.onClick();await tick();
  button(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'),'라온 보호자 · 아빠').props.onClick();
  find(render(),n=>n.props?.['aria-label']==='관계').props.onChange({target:{value:'할머니'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.ok(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'));assert.deepEqual(globalThis.created,[]);
  button(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'),'라온 보호자 · 아빠').props.onClick();
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.created.length,1);assert.equal(globalThis.created[0].pickup_guardian_id,'dad');
});
test('[TEST] AI 카드 본문을 고친 뒤에도 원문의 엄마와 등록 아빠 불일치를 물어요',async t=>{
  t.after(()=>{globalThis.guardians=[];});
  globalThis.created=[];globalThis.reads=[];globalThis.guardians=[{id:'dad',display_name:'라온 보호자',relation:'father'}];
  globalThis.readResult={when:{date:null},care:{pickup_relation:'엄마'}};
  const render=draft({kind:'pickup',body:'엄마가 데리러 가요',date:null,fill:{pickup_relation:'엄마'}});
  button(render(),'라온 보호자 · 아빠').props.onClick();
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'엄마가 픽업 부탁드려용'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.ok(find(render(),n=>n.props?.['aria-label']==='누가 오시나요'));assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 재읽기 실패는 실패라고 말하고 이미 보이던 관계와 빈 날짜를 보존해요',async()=>{
  globalThis.created=[];globalThis.reads=[];globalThis.readResult=null;
  const render=draft({kind:'pickup',body:'할머니가 가요',date:undefined,unclear:true,parsed:true});
  assert.equal(find(render(),n=>n.props?.['aria-label']==='관계').props.value,'할머니');
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'할머니가 데리러 가요'}});
  await button(render(),'보내기').props.onClick();await tick();
  const message=find(render(),n=>n.props?.role==='alert').props.children;
  assert.match(message,/글을 읽지 못했어요/);assert.match(message,/언제 할 일인지 날짜를 골라 주세요/);assert.doesNotMatch(message,/글을 다시 읽었어요/);
  assert.equal(find(render(),n=>n.props?.['aria-label']==='관계').props.value,'할머니');assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 카드에서 새로 읽은 급한 글은 접수 전에 전화할 길을 보여요',async()=>{
  globalThis.created=[];globalThis.readResult={when:{date:null},care:{},urgent:true};
  const render=draft({kind:'medication',body:'약 부탁해요',date:null,parsed:true});
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'약 부탁해요. 지금 급해요'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.ok(find(render(),n=>n.type?.name==='OrgCallCard'));assert.deepEqual(globalThis.created,[]);
});
test('[TEST] 서버가 알려 준 422의 먹일 양 오류를 다른 문장으로 덮지 않아요',async()=>{
  globalThis.created=[];
  const render=draft({kind:'medication',body:'약 부탁해요',date:null,parsed:true});
  await button(render(),'보내기').props.onClick();await tick();
  const refuse=problem=>globalThis.sendCallbacks.onError(new ApiError(422,'입력한 값을 다시 확인해 주세요.','VALIDATION_FAILED',{fields:[{field:'medication_dose',problem}]}));
  refuse('Value error, 먹일 양이 0 이하예요. 약 봉투의 양을 다시 확인해 주세요.');
  assert.equal(find(render(),n=>n.props?.role==='alert').props.children,'먹일 양이 0 이하예요. 약 봉투의 양을 다시 확인해 주세요.');
  refuse('String should have at most 100 characters');
  assert.match(find(render(),n=>n.props?.role==='alert').props.children,/맞지 않는 칸이 있어요/);
});


test('[TEST] 직접 고른 날짜가 있어도 재읽기 실패는 한 번 알리고 그 날과 기존 칸을 지켜요',async()=>{
  globalThis.created=[];globalThis.reads=[];globalThis.readResult=null;
  const render=draft({kind:'pickup',body:'할머니가 가요',date:undefined,unclear:true,parsed:true});
  find(render(),n=>n.type?.name==='DayPick').props.onPick('2027-01-08');
  find(render(),n=>n.type==='textarea').props.onChange({target:{value:'할머니가 데리러 가요'}});
  await button(render(),'보내기').props.onClick();await tick();
  assert.deepEqual(globalThis.created,[]);assert.match(find(render(),n=>n.props?.role==='alert').props.children,/글을 읽지 못했어요/);
  await button(render(),'보내기').props.onClick();await tick();
  assert.equal(globalThis.reads.length,1);assert.equal(globalThis.created[0].care_date,'2027-01-08');assert.equal(globalThis.created[0].pickup_relation,'할머니');
});
