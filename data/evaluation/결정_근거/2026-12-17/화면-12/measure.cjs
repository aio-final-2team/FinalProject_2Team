/* [TEST] 고정된 제품 함수를 불러 API와 화면 훅만 대역으로 두어요. */
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const {performance} = require('node:perf_hooks');
const ts = require(process.env.TYPESCRIPT_MODULE || 'typescript');
const root = process.cwd();
const out = process.env.EVIDENCE_OUT;
const commit = 'ad2958dfe0059d6ebeb67435fb1b72a22d733840';

function load(source, mocks) {
  const js = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,
    target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;
  const module = {exports:{}};
  vm.runInNewContext(js,{module,exports:module.exports,require:(name)=>{
    assert.ok(name in mocks,`[TEST] 허용하지 않은 모듈: ${name}`); return mocks[name];
  }},{timeout:3000});
  return module.exports;
}
function save(n,name,data){
  fs.writeFileSync(path.join(out,`화면-${n}`,name),JSON.stringify({commit,...data},null,2)+'\n');
  console.log(`[TEST] 화면-${n} 결과 저장`);
}

async function consultations(){
  const full = fs.readFileSync(path.join(root,'apps/web/src/features/parent/ParentFeaturePages.tsx'),'utf8');
  const start=full.indexOf('const fetchAllMyRequests =');
  const end=full.indexOf('export function ParentBusPage()',start);
  assert.ok(start>0&&end>start);
  const extracted='import {api} from "@/api/client";\nexport '+full.slice(start,end);
  const cases=[];
  for(const total of [50,101,501]){
    let active=0,peak=0;
    const calls=[];
    const rows=Array.from({length:total},(_,i)=>({id:`[TEST]-${i}`,type:i%7===0||i===total-1?'consultation':'inquiry'}));
    const api=async(url)=>{
      const query=new URL(url,'https://example.invalid').searchParams;
      const page=Number(query.get('page')),size=Number(query.get('size'));
      calls.push({page,size}); active++;peak=Math.max(peak,active);
      await new Promise(resolve=>setTimeout(resolve,5)); active--;
      return {items:rows.slice((page-1)*size,page*size),total,page,size};
    };
    const fn=load(extracted,{'@/api/client':{api}}).fetchAllMyRequests;
    const begin=performance.now();const got=await fn();const elapsed=performance.now()-begin;
    // 필터식도 제품 파일의 한 줄을 그대로 불러와요.
    const filterLine=full.match(/const consultations = (.*);/)[1];
    const selected=vm.runInNewContext(filterLine,{requests:{data:got}},{timeout:1000});
    const want=rows.filter(r=>r.type==='consultation');
    assert.deepEqual(Array.from(selected,r=>r.id),want.map(r=>r.id));
    assert.equal(got.items.length,total);
    cases.push({total,requests:calls.length,calls,peak_concurrent:peak,
      consultations:want.length,returned_consultations:selected.length,missing:0,
      last_item_is_consultation:selected.at(-1).id===rows.at(-1).id,
      mock_page_delay_ms:5,elapsed_ms:Number(elapsed.toFixed(3))});
  }
  save(12,'results.json',{compiler_version:ts.version,cases,
    limitations:['API는 페이지마다 5ms 기다리는 대역이에요','고정 목록의 누락과 동시 요청만 확인했어요','실제 서버 통신·화면 표시 시간은 재지 않았어요']});
}

async function records(){
  const source=fs.readFileSync(path.join(root,'apps/web/src/features/records/store.ts'),'utf8');
  let entries=[],posted=[],toasts=[];
  const mocks={
    '@tanstack/react-query':{
      useQueryClient:()=>({invalidateQueries:()=>{}}),
      useQuery:options=>({data:options.select(entries)}),
      useMutation:options=>({mutate:options.mutationFn,mutateAsync:options.mutationFn,isPending:false})},
    '@/api/client':{api:async(url,options)=>{posted.push(JSON.parse(options.body));return {};}},
    '@/api/staff':{kstHm:()=> '09:00'},
    '@/components/Toast':{useToast:()=>message=>toasts.push(message)}
  };
  const {useRecords}=load(source,mocks);
  const cases=[];
  for(const length of [499,500,501]){
    posted=[];toasts=[];
    const input='가'.repeat(length-1)+'끝';
    await useRecords('[TEST]-class','2026-12-17').add('[TEST]-child',input);
    cases.push({input_length:input.length,input_ends_with:'끝',sent_length:posted[0].body.length,
      sent_ends_with_marker:posted[0].body.endsWith('끝'),lost_characters:input.length-posted[0].body.length,
      hook_warning_count:toasts.length,body:posted[0].body});
  }
  entries=[{id:'one',child_id:'[TEST]-child',created_at:'2026-12-17T00:00:00Z',body:'가'.repeat(250)},
           {id:'two',child_id:'[TEST]-child',created_at:'2026-12-17T01:00:00Z',body:'나'.repeat(248)+'끝'}];
  const memo=useRecords('[TEST]-class','2026-12-17').memoOf('[TEST]-child');
  assert.equal(memo.length,500);assert.equal(memo.endsWith('끝'),false);
  save(13,'frontend.json',{compiler_version:ts.version,cases,
    merged:{input_lengths:[250,249],separator_length:2,total_length:501,sent_length:memo.length,
            lost_characters:1,ends_with_marker:memo.endsWith('끝'),body:memo},
    limitations:['제품 저장 훅의 요청 본문과 메모 반환을 확인했어요','화면을 누르거나 서버에 저장한 결과는 아니에요','전체 화면의 안내 여부와 이모지는 확인하지 않았어요']});
}
(async()=>{await consultations();await records();})().catch(error=>{console.error('[TEST]',error);process.exitCode=1;});
