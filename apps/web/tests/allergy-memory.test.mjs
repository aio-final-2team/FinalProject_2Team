import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { candidates, memoryPage, confirmLabel, splitRows } = await fixture(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { allergyConfirmLabel, splitAllergyRows } from '@/api/memory';
  import { MemoryCandidates } from '@/features/parent/MemoryCandidates';
  import { MemoryPage } from '@/features/teacher/MemoryPage';
  export const confirmLabel = allergyConfirmLabel;
  export const splitRows = splitAllergyRows;
  export const candidates = (props) => renderToStaticMarkup(<MemoryRouter><MemoryCandidates {...props} onSay={() => {}} /></MemoryRouter>);
  export const memoryPage = (role, state) => {
    Object.assign(globalThis, state);
    return renderToStaticMarkup(<MemoryRouter><MemoryPage role={role} /></MemoryRouter>);
  };
`, {
  '@/api/client': `export class ApiError extends Error { constructor(s){ super(); this.status = s; } } export const api = async () => ({});`,
  '@/v2/parent/data': `export const useMe = () => ({ data: { children: globalThis.children ?? [] } });`,
  '@/components/Button': `export const Button = ({ children, ...p }) => <button {...p}>{children}</button>;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => <>{children}</>;`,
  '@/components/ScreenTop': `export const ScreenTop = ({ title, sub }) => <header><h1>{title}</h1><p>{sub}</p></header>;`,
  '@/components/Sheet': `export const Sheet = ({ open, title, children }) => open ? <div role="dialog"><h2>{title}</h2>{children}</div> : null;`,
  '@/components/StateView': `export const StateView = ({ title }) => <div>{title}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/domain/datetime': `export const fmtDate = () => '12월 30일';`,
  '@/domain/agentNames': `export const AGENT = { memory: '기억 AI' }; export const MEMORY_TITLE = '유치온이 기억한 내용';`,
  '@tanstack/react-query': `
    export const useQuery = () => ({ data: globalThis.memories ?? [], isPending: false, isError: false, refetch: async () => ({ data: globalThis.memories ?? [] }) });
    export const useMutation = () => ({ mutate: () => {}, isPending: false });
    export const useQueryClient = () => ({ invalidateQueries: () => {} });
  `,
});

test('[TEST] 빠지는 항목이 있는 확인 카드는 단추에도 무엇이 빠지는지 보여 줘요', () => {
  assert.equal(confirmLabel(false, []), '기억하기');
  assert.equal(confirmLabel(false, ['땅콩']), '땅콩 빼고 기억하기');
  assert.equal(confirmLabel(false, ['우유', '땅콩']), '우유, 땅콩 빼고 기억하기');
  assert.equal(confirmLabel(false, ['우유', '땅콩', '달걀']), '우유 외 2개 빼고 기억하기');
  assert.equal(confirmLabel(true, ['우유', '땅콩']), '모두 지우기');

  const html = candidates({
    items: [{
      id: 10, child_name: '마루', content: '우유 알레르기가 있어요.',
      category: '알레르기', items: ['우유'], existing_items: ['우유', '땅콩'], removed_items: ['땅콩'],
    }],
  });
  assert.match(html, /마루 · 알레르기/);
  assert.match(html, /우유 알레르기가 있어요\./);
  assert.match(html, /기존 알레르기: 우유, 땅콩/);
  assert.match(html, /빠지는 항목: 땅콩/);
  assert.match(html, />땅콩 빼고 기억하기</);
  assert.match(html, /href="\/parent\/memory#allergy".*직접 고치기/);

  const clearHtml = candidates({
    items: [{
      id: 11, child_name: '마루', content: '등록된 알레르기(우유, 땅콩)를 모두 지워요.',
      category: '알레르기', items: [], existing_items: ['우유', '땅콩'], removed_items: ['우유', '땅콩'], clear_allergy: true,
    }],
  });
  assert.match(clearHtml, /모두 지우기.*그대로 두기/);
});

test('[TEST] 이름 불일치·애매한 말 안내 카드와 편집 링크가 떠요', () => {
  const html = candidates({
    items: [],
    allergyCheck: {
      child_id: 'c1', child_name: '마루', reason: 'unmatched_remove',
      message: '계란은 지금 등록된 알레르기 목록에 없어 바로 빼지 않았어요. 이름이 다를 수 있으니 알레르기 목록에서 직접 고쳐 주세요.',
      existing_items: ['우유', '달걀'], dropped_items: [], ambiguous_items: ['계란'],
    },
  });
  assert.match(html, /알레르기 내용을 확인해 주세요/);
  assert.match(html, /계란은 지금 등록된 알레르기 목록에 없어/);
  assert.match(html, /지금 등록된 알레르기: 우유, 달걀/);
  assert.match(html, /href="\/parent\/memory#allergy".*알레르기 확인하고 고치기/);
});

test('[TEST] 옛 메모(품목 미정·본문 추가 음식)와 관리 품목을 나눠 보여 주고 대기 제거 카드 단추에도 빠지는 항목을 표시해요', () => {
  const rows = [
    { id: 2, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '달걀 알레르기가 있어요.', confirm_status: 'confirmed', created_at: '2026-12-30T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['달걀'] } },
    { id: 3, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '견과류는 호두까지 조심해 주세요.', confirm_status: 'confirmed', created_at: '2026-12-28T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: null } },
    { id: 4, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '우유, 땅콩, 메밀 알레르기가 있어요.', confirm_status: 'confirmed', created_at: '2026-12-27T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['우유', '땅콩'] } },
  ];
  const split = splitRows(rows);
  assert.deepEqual(split.items, ['달걀']);
  assert.deepEqual(split.legacy.map((r) => r.id), [3, 4]);
  assert.deepEqual(split.baseIds, [2, 3, 4]);

  const html = memoryPage('parent', {
    children: [{ id: 'c1', display_name: '마루' }, { id: 'c2', display_name: '바다' }],
    memories: [
      { id: 1, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '우유 알레르기가 있어요.', confirm_status: 'confirmed', created_at: '2026-12-29T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['우유'], superseded_by: 2 } },
      ...rows,
      { id: 5, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '달걀 알레르기가 있어요.', confirm_status: 'pending', created_at: '2026-12-30T10:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['달걀'], existing_items: ['달걀', '땅콩'], removed: ['땅콩'] } },
    ],
  });
  assert.match(html, /id="allergy"/);
  assert.match(html, /마루 알레르기.*달걀.*고치기/);
  assert.match(html, /견과류는 호두까지 조심해 주세요\./);
  assert.match(html, /우유, 땅콩, 메밀 알레르기가 있어요\./);
  assert.match(html, /바다 알레르기.*등록된 알레르기가 없어요.*등록하기/);
  assert.doesNotMatch(html, />우유 알레르기가 있어요\.</);
  assert.match(html, />땅콩 빼고 기억하기</);

  const staffHtml = memoryPage('director', { children: [], memories: [] });
  assert.doesNotMatch(staffHtml, /id="allergy"/);
});
