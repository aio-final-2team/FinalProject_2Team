import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { distinctNotifications } = await fixture(`export { distinctNotifications } from '@/api/notifications';`, {
  '@/api/client': 'export const api = () => {};',
});
test('[TEST] W-19 같은 글과 같은 이름도 알림 id가 다르면 두 건이다', () => {
  const first = {id:1, kind:'class_photo_published', subject_id:'a', child_name:'하늘', title:'새 사진', body:'사진을 보세요'};
  const second = {...first, id:2, subject_id:'b'};
  assert.deepEqual(distinctNotifications([first, second, first]), [first, second]);
  assert.equal(distinctNotifications([first, {...first,id:3}]).length, 2);
});

test('[TEST] W-21 보호자 알림 제목과 본문의 단어를 바꾸지 않는다', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { NotificationRow } from '@/components/NotificationRow';
    export const render = n => renderToStaticMarkup(<NotificationRow n={n} onOpen={() => {}} />);
  `, { '@/components/Icon': 'export const Icon = () => null;' });
  const html = render({kind:'feed_comment', title:'반려동물 체험', body:'새 카드가 왔어요', deliver_after:'2026-12-29T00:00:00Z'});
  assert.match(html, /반려동물 체험/);
  assert.match(html, /새 카드가 왔어요/);
});
