import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { conversationOf } = await fixture(`export { conversationOf } from '@/v2/live/AskV2';`, {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => {};',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/api/reviews': 'export const useFollowups = () => ({});',
  '@/app/session': 'export const useSession = () => ({});',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Facts = () => null;',
  '@/v2/live/media': 'export const useClassId = () => null; export const useKids = () => ({}); export const thisWeek = () => ({}); export const EvidenceChips = () => null;',
});
const action = (title = '회의') => ({kind:'busy_add', title, before:[{key:'date',text:'12월 31일',value:'secret-id'}],after:[{key:'time',text:'14:00 ~ 15:00',value:'secret-id'}],steps:[{method:'POST',path:'/secret',body:{user_id:'secret-id'}}]});

test('[TEST] 최근 3턴 중 조회 턴은 고정 업무 이름만 보내고 본문을 전혀 보내지 않는다', () => {
  const result = conversationOf([
    {id:1,q:'빠질 옛말'}, {id:2,q:'앞 질문',a:'서버에서 읽은 투약 원문'},
    {id:3,q:'하늘 상담 요청본문',tasks:['consult'],contextAnswer:'서버답본문',snapshot:[{key:'consult',say:'보여 준 당시 1건',title:'상담본문',lines:['보호자본문'],facts:[['아이이름','하늘']],rows:[{title:'하늘 상담',line:'기다려요',id:'secret-id',to:'/secret'}]}]},
    {id:4,q:'회의 넣어 줘',actions:[action()]}, {id:5,q:'실패한 질문',error:true}, {id:6,q:'진행 중',pending:true},
  ]);
  assert.deepEqual(result.recent.map(x=>x.question), ['앞 질문','상담 준비','회의 넣어 줘']);
  assert.equal(result.recent[1].answer, '');
  assert.doesNotMatch(JSON.stringify(result), /secret-id|\/secret|투약 원문|하늘|요청본문|서버답본문|보여 준 당시|상담본문|보호자본문|아이이름|기다려요|빠질 옛말|실패한 질문|진행 중/);
  assert.equal(result.pending_actions[0].after[0].text,'14:00 ~ 15:00');
});

test('[TEST] 실행·완료·중단·취소한 카드 모두 미확인 목록에서 빼고 결과 본문은 보내지 않는다', () => {
  for (const state of ['running','done','stopped','dropped']) {
    const result = conversationOf([{id:1,q:'회의 넣어 줘',actions:[action()],results:{0:{state,text:`${state} 상태`}}}]);
    assert.deepEqual(result.pending_actions,[]);
    assert.equal(result.recent[0].answer,'');
  }
});

test('[TEST] 카드·필드·질문·표시 글 상한을 지킨다', () => {
  const result = conversationOf([{id:1,q:'질'.repeat(2200),contextAnswer:'답'.repeat(2200),actions:Array.from({length:5},()=>({...action('제'.repeat(400)),after:Array.from({length:10},()=>({key:'k'.repeat(50),text:'글'.repeat(2500)}))}))}]);
  assert.equal(result.recent[0].question.length,2000);
  assert.equal(result.recent[0].answer.length,2000);
  assert.equal(result.pending_actions.length,3);
  assert.equal(result.pending_actions[0].title.length,300);
  assert.equal(result.pending_actions[0].after.length,8);
  assert.equal(result.pending_actions[0].after[0].text.length,2000);
  assert.equal(result.pending_actions[0].after[0].key.length,40);
});

test('[TEST] 일반 되묻기·자료 답은 서버가 가린 context_answer 스냅샷으로 잇고 원문 a는 보내지 않는다', () => {
  const result = conversationOf([
    {id:1,q:'겨울놀이는 언제예요?',a:'가리기 전 원답',contextAnswer:'겨울놀이는 1월 5일이에요.'},
    {id:2,q:'그날 회의 넣어 줘',a:'원 답',contextAnswer:'몇 시부터 몇 시까지인가요?'},
    {id:3,q:'우리 반 약?',a:'해열제 5ml 먹여요',contextAnswer:''},
  ]);
  assert.equal(result.recent[0].answer,'겨울놀이는 1월 5일이에요.');
  assert.equal(result.recent[1].answer,'몇 시부터 몇 시까지인가요?');
  assert.equal(result.recent[2].answer,'');
  assert.doesNotMatch(JSON.stringify(result),/해열제|원답|원 답/);
});


test('[TEST] snapshot의 빈 배열·옛 저장·완료카드도 원문을 다시 보내지 않는다', () => {
  for (const snapshot of [[], [{key:'consult-wait',say:'비밀본문'}]]) {
    const result=conversationOf([{id:1,q:'하늘 요청본문',snapshot,contextAnswer:'비밀답',contextToken:'비밀토큰',actions:[action('하늘 본문')],results:{0:{state:'done',text:'보호자본문'}}}]);
    assert.doesNotMatch(JSON.stringify(result),/하늘|요청본문|비밀|보호자본문/);
    assert.equal(result.recent[0].answer,'');
    assert.deepEqual(result.pending_actions,[]);
  }
});

test('[TEST] 일반 답의 서명은 같은 답과 전달하고 조회 턴에는 실리지 않는다', () => {
  const result=conversationOf([{id:1,q:'언제?',contextAnswer:'1월 5일',contextToken:'signed'}, {id:2,q:'하늘 기록',tasks:['notes'],contextAnswer:'비밀답',contextToken:'private',snapshot:[]}]);
  assert.equal(result.recent[0].context_token,'signed');
  assert.equal(result.recent[1].context_token,undefined);
});
