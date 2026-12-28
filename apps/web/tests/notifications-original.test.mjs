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

test('[TEST] W-19 글이 같은 두 아이 사진 알림은 알림함에서도 두 줄이고 읽음도 따로다', async () => {
  const { groupParentAlerts } = await fixture(`export { groupParentAlerts } from '@/v2/parent/alertLines';`);
  const photo = {kind:'class_photo_published', request_id:null, child_name:'하늘', title:'새 사진', body:'사진을 보세요', deliver_after:'2026-12-29T00:00:00Z'};
  const rows = groupParentAlerts([{...photo,id:1,subject_id:'a',read_at:'2026-12-29T01:00:00Z'}, {...photo,id:2,subject_id:'b',read_at:null}]);
  assert.deepEqual(rows.map((row) => [row.n.subject_id, row.unread]), [['a', false], ['b', true]]);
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
