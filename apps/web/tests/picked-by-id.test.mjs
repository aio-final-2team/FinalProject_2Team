import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] W-1 이름이 같은 아이도 아이 id로 자기 사진을 찾아요', async () => {
  const kids = [{ id: 'k1', display_name: '하늘', profile_photo: { file_url: 'first.png' } }, { id: 'k2', display_name: '하늘', profile_photo: { file_url: 'second.png' } }];
  const { row } = await fixture(`
    import {renderToStaticMarkup} from 'react-dom/server';
    import {ListRow} from '@/v2/live/ListRow';
    export const row = (p) => renderToStaticMarkup(<ListRow title="하원" {...p}/>);
  `, {
    '@tanstack/react-query': `export const useQuery=(o)=>o.queryKey[0]==='v2-kids'?{data:globalThis.kids}:{data:undefined}; export const useQueries=()=>[];`,
    '@/app/session': `export const useSession=()=>({user:{classroom_ids:['c']}});`,
    '@/api/client': `export const api=()=>{}; export class ApiError extends Error{};`,
    '@/api/feed': `export const usePhotoUrl=(p)=>({data:p||undefined});`,
    '@/api/documents': `export const useDocuments=()=>({});`,
    '@/v2/live/OnState': `export const OnState=()=>null;`,
  });
  for (const list of [kids, [...kids].reverse()]) {
    globalThis.kids = list;
    assert.match(row({ name: '하늘', childId: 'k2' }), /second.png/);
    assert.doesNotMatch(row({ name: '하늘', childId: 'k2' }), /first.png/);
    for (const childId of [undefined, null, 'gone']) assert.doesNotMatch(row({ name: '하늘', childId }), /first.png|second.png/);
  }
  delete globalThis.kids;
});

test('[TEST] W-2 이름이 같은 인계자는 관계로 가르고, 못 가르면 단추를 내지 않아요', async () => {
  const { guardianChips } = await fixture(`export {guardianChips} from '@/v2/parent/guardianChips';`);
  const g = (id, display_name, relation) => ({ id, display_name, relation });
  assert.deepEqual(guardianChips([g('1', '김봄', 'mother'), g('2', '김봄', 'grandparent'), g('3', '이솔', 'father')]), [
    { id: '1', name: '김봄', rel: '엄마', label: '김봄 · 엄마' }, { id: '2', name: '김봄', rel: '조부모', label: '김봄 · 조부모' }, { id: '3', name: '이솔', rel: '아빠', label: '이솔 · 아빠' }]);
  assert.deepEqual(guardianChips([g('1', '김봄', 'other'), g('2', '김봄', 'other'), g('3', '이솔', 'father')]).map((c) => c.id), ['3']);
  assert.deepEqual(guardianChips([{ id: '1', display_name: '김봄' }, { id: '2', display_name: '김봄' }]), []); // 관계를 안 주는 옛 서버
});

test('[TEST] W-14 원이 쉰 날과 못 읽은 날은 빠진 알림장이라고 하지 않아요', async () => {
  const { missingDays } = await fixture(`export {missingDays} from '@/v2/parent/BuddyFound';`, {
    '@/api/feed': `export const useAlbum=()=>({});`, '@/api/classPhotos': `export const useFamilyClassPhotos=()=>({}); export const onePerFile=(x)=>x;`,
    '@/api/requests': `export const useMyRequests=()=>({});`, '@/api/meals': `export const allergyLine = a => a.answer === 'yes' ? a.item + ' 들어가요 · ' + a.foods.join(', ') : a.item + ' 아직 확인 안 됐어요 · ' + a.foods.join(', '); export const useMeals=()=>({data:[]}); export const NO_MARK=''; export const noMark=()=>false;`, '@/api/staff': `export const calendarQuery=()=>({}); export const kstDate=()=>''; export const kstDay=()=>''; export const kstHm=()=>''; export const useCalendar=()=>({});`,
    '@/components/AuthPhoto': `export const AuthPhoto=()=>null;`, '@/v2/parent/data': `export const md=(d)=>d; export const notesOn=()=>({}); export const useBus=()=>({});`,
    '@/v2/parent/Todo': `export const ConsultLine=()=>null; export const ReqLine=()=>null;`,
  });
  const days = ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04'], mine = [{ child_id: 'me' }], other = [{ child_id: 'you' }];
  assert.deepEqual(missingDays(days, ['2026-12-02'], [mine, [], other, []], 'me'), ['2026-12-03', '2026-12-04']);
  assert.deepEqual(missingDays(days, [], [mine, [], undefined, mine], 'me'), ['2026-12-02']);
  assert.deepEqual(missingDays(days, undefined, [mine, [], other, []], 'me'), []);
});
