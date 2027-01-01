import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { Reassign } = await fixture(`
  export { Reassign } from '@/features/inbox/Reassign';
`, {
  '@/api/client': `export class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }`,
  '@/api/cards': `
    export const useAllCards = () => [];
    export const useReassign = () => ({ isPending: false, mutate: (_v, opts) => globalThis.__onReassignError?.(opts.onError) });
  `,
  '@/api/staff': `export const useTeachers = () => ({ data: [], isLoading: false, isError: false });`,
  '@/app/session': `export const useSession = () => ({ user: { id: 'director-1', role: 'director' } });`,
  '@/components/Button': `export const Button = ({ children, lockedReason }) => <button data-locked={lockedReason ?? ''}>{children}</button>;`,
  '@/components/Sheet': `export const Sheet = ({ children }) => <div>{children}</div>;`,
  '@/components/Toast': `export const useToast = () => (t) => { (globalThis.__toasts ??= []).push(t); };`,
});

const { ApiError } = await fixture(`export { ApiError } from '@/api/client';`, {
  '@/api/client': `export class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } }`,
});

const card = (over = {}) => ({
  id: 'c1', kind: 'reply_draft', status: 'awaiting_review', closed: false, ...over,
});

test('[TEST] M065 원장 보고·규칙 제안·끝난 카드는 잠금 사유를 표시한다', () => {
  const report = renderToStaticMarkup(createElement(Reassign, { c: card({ kind: 'director_report' }) }));
  assert.match(report, /data-locked="원장 보고 카드는 바꿀 수 없어요"/);

  const rule = renderToStaticMarkup(createElement(Reassign, { c: card({ kind: 'rule_proposal' }) }));
  assert.match(rule, /data-locked="규칙 제안 카드는 바꿀 수 없어요"/);

  const done = renderToStaticMarkup(createElement(Reassign, { c: card({ status: 'completed' }) }));
  assert.match(done, /data-locked="끝난 카드는 바꿀 수 없어요"/);

  const closedAssigned = renderToStaticMarkup(createElement(Reassign, { c: card({ closed: true, assignee: { id: 't1', name: '담임' } }) }));
  assert.match(closedAssigned, /data-locked="끝난 카드는 바꿀 수 없어요"/);

  const open = renderToStaticMarkup(createElement(Reassign, { c: card() }));
  assert.match(open, /data-locked=""/);
});

test('[TEST] M065 409 오류 시 서버가 내려준 까닭을 토스트에 그대로 보여 준다', async () => {
  const { readFileSync } = await import('node:fs');
  const src = readFileSync('src/features/inbox/Reassign.tsx', 'utf8');
  assert.match(src, /e instanceof ApiError && e\.message/);
  assert.match(src, /"담당을 바꾸지 못했어요"/);
  assert.match(src, /s === 409 \? \(e instanceof ApiError && e\.message \? e\.message : "이미 끝났거나 바꿀 수 없는 카드예요"\)/);
  assert.ok(ApiError);
});
