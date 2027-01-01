import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const { Reassign } = await fixture(`
  export { Reassign } from '@/features/inbox/Reassign';
`, {
  '@/api/client': `export class ApiError extends Error {}`,
  '@/api/cards': `
    export const useAllCards = () => [];
    export const useReassign = () => ({ isPending: false, mutate: () => {} });
  `,
  '@/api/staff': `
    export const useTeachers = () => ({
      data: [
        { id: 't-current', display_name: '별빛담임', classrooms: [{ id: 'c1', name: '별빛반' }] },
        { id: 't-other', display_name: '햇님담임', classrooms: [{ id: 'c2', name: '햇님반' }] },
      ],
      isLoading: false,
      isError: false,
    });
  `,
  '@/app/session': `export const useSession = () => ({ user: { id: 'director-1', role: 'director' } });`,
  '@/components/Button': `export const Button = ({ children }) => <button>{children}</button>;`,
  '@/components/Sheet': `export const Sheet = ({ children }) => <div data-sheet>{children}</div>;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
});

test('[TEST] 9번: useAllCards(100건 한도)에 카드가 없어도 c.assignee로 현재 담당을 라디오 목록에서 제외한다', () => {
  const html = renderToStaticMarkup(
    createElement(Reassign, {
      c: {
        id: 'card-over-100',
        kind: 'reply_draft',
        status: 'awaiting_review',
        closed: false,
        assignee: { id: 't-current', name: '별빛담임', role: 'teacher' },
      },
    }),
  );
  assert.match(html, /지금 담당은 별빛담임이에요/);
  const radioArea = html.slice(html.indexOf('role="radiogroup"'));
  assert.doesNotMatch(radioArea, /별빛담임/);
  assert.match(radioArea, /햇님담임/);
});
