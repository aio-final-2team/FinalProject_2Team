import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { candidates, memoryPage } = await fixture(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { MemoryCandidates } from '@/features/parent/MemoryCandidates';
  import { MemoryPage } from '@/features/teacher/MemoryPage';
  export const candidates = (props) => renderToStaticMarkup(<MemoryRouter><MemoryCandidates {...props} onSay={() => {}} /></MemoryRouter>);
  export const memoryPage = (role, state) => {
    Object.assign(globalThis, state);
    return renderToStaticMarkup(<MemoryRouter><MemoryPage role={role} /></MemoryRouter>);
  };
`, {
  '@/api/client': `export class ApiError extends Error { constructor(s){ super(); this.status = s; } }`,
  '@/api/memory': `
    export const KIND_LABEL = { rejection_reason: '거절한 이유', preference: '선호', tone: '말투', care_note: '돌봄 메모', saved_answer: '승인한 답', rule: '규칙' };
    export const REASON_LABEL = {};
    export const isDeletable = (m) => m.source === 'memory' || typeof m.id === 'number';
    export const isSuperseded = (m) => m.structured?.superseded_by != null;
    export const careCategory = (m) => typeof m.structured?.category === 'string' ? m.structured.category : null;
    export const allergyItemsOf = (m) => Array.isArray(m.structured?.items) ? m.structured.items : [];
    export const statusOf = (m) => m.structured?.status;
    export const useMemories = () => ({ data: globalThis.memories ?? [], isPending: false, isError: false, refetch: () => {} });
    export const useDeleteMemory = () => ({ mutate: () => {}, isPending: false });
    export const useConfirmMemory = () => ({ mutate: () => {}, isPending: false });
    export const useSavedAnswerStatus = () => ({ mutate: () => {}, isPending: false });
    export const useRuleDecision = () => ({ mutate: () => {}, isPending: false });
    export const useSaveAllergies = () => ({ mutate: () => {}, isPending: false });
  `,
  '@/v2/parent/data': `export const useMe = () => ({ data: { children: globalThis.children ?? [] } });`,
  '@/components/Button': `export const Button = ({ children, ...p }) => <button {...p}>{children}</button>;`,
  '@/components/QueryState': `export const QueryState = ({ children }) => <>{children}</>;`,
  '@/components/ScreenTop': `export const ScreenTop = ({ title, sub }) => <header><h1>{title}</h1><p>{sub}</p></header>;`,
  '@/components/Sheet': `export const Sheet = ({ open, title, children }) => open ? <div role="dialog"><h2>{title}</h2>{children}</div> : null;`,
  '@/components/StateView': `export const StateView = ({ title }) => <div>{title}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/domain/datetime': `export const fmtDate = () => '12월 30일';`,
  '@/domain/agentNames': `export const AGENT = { memory: '기억 AI' }; export const MEMORY_TITLE = '유치온이 기억한 내용';`,
});

test('[TEST] 알레르기 확인 후보에는 분류·기존 항목·빠지는 항목과 직접 고치기 링크가 보여요', () => {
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
  assert.match(html, /href="\/parent\/memory#allergy".*직접 고치기/);

  const clearHtml = candidates({
    items: [{
      id: 11, child_name: '마루', content: '등록된 알레르기(우유, 땅콩)를 모두 지워요.',
      category: '알레르기', items: [], existing_items: ['우유', '땅콩'], removed_items: ['우유', '땅콩'], clear_allergy: true,
    }],
  });
  assert.match(clearHtml, /모두 지우기.*그대로 두기/);
});

test('[TEST] 조용한 누락 안내가 있으면 저장 후보 없이도 확인 카드와 편집 링크를 띄워요', () => {
  const html = candidates({
    items: [],
    allergyCheck: {
      child_id: 'c1', child_name: '마루', reason: 'silent_drop',
      message: '기존 알레르기(우유, 땅콩)가 빠질 수 있어 바로 저장하지 않았어요. 알레르기 목록에서 직접 확인해 주세요.',
      existing_items: ['우유', '땅콩'], dropped_items: ['우유', '땅콩'], ambiguous_items: [],
    },
  });
  assert.match(html, /알레르기 내용을 확인해 주세요/);
  assert.match(html, /지금 등록된 알레르기: 우유, 땅콩/);
  assert.match(html, /href="\/parent\/memory#allergy".*알레르기 확인하고 고치기/);
});

test('[TEST] 보호자 기억 화면은 알레르기 직접 편집 칸을 보여 주고 바뀐 옛 기억은 숨겨요', () => {
  const html = memoryPage('parent', {
    children: [{ id: 'c1', display_name: '마루' }, { id: 'c2', display_name: '바다' }],
    memories: [
      { id: 1, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '우유와 땅콩을 피해주세요.', confirm_status: 'confirmed', created_at: '2026-12-29T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['우유', '땅콩'], superseded_by: 2 } },
      { id: 2, kind: 'care_note', child_id: 'c1', child_name: '마루', title: '마루 돌봄 메모', content: '우유, 땅콩, 달걀 알레르기가 있어요.', confirm_status: 'confirmed', created_at: '2026-12-30T09:00:00+09:00', source: 'memory', structured: { category: '알레르기', items: ['우유', '땅콩', '달걀'] } },
    ],
  });
  assert.match(html, /id="allergy"/);
  assert.match(html, /마루 알레르기.*우유 · 땅콩 · 달걀.*고치기/);
  assert.match(html, /바다 알레르기.*등록된 알레르기가 없어요.*등록하기/);
  assert.doesNotMatch(html, /우유와 땅콩을 피해주세요\./);
  assert.match(html, /<b[^>]*>알레르기<\/b>/);

  // 교사·원장 화면에는 보호자 알레르기 편집 칸이 나오지 않아요
  const staffHtml = memoryPage('director', { children: [], memories: [] });
  assert.doesNotMatch(staffHtml, /id="allergy"/);
});
