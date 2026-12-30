import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] PhotoViewer는 자동 확정·반 아이 아님 얼굴도 이름 바꾸기 링크로 열 수 있어요', async () => {
  const { faceEditPath, render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import PhotoViewer, { faceEditPath } from '@/v2/live/PhotoViewer';
    export { faceEditPath };
    export function render(props) {
      return renderToStaticMarkup(
        <MemoryRouter>
          <PhotoViewer {...props} />
        </MemoryRouter>
      );
    }
  `, {
    '@/api/feed': `export const usePhotoUrl = () => ({ data: 'blob:photo' });`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
  });

  const auto = { id: 'f-auto', box: [10, 10, 90, 90], child_id: 'c1', decision: 'auto', decided_by: null };
  const notClass = { id: 'f-none', box: [100, 10, 180, 90], child_id: null, decision: 'unknown', decided_by: 't1' };
  const ambig = { id: 'f-q', box: [190, 10, 270, 90], child_id: null, decision: 'ambiguous', decided_by: null };
  assert.equal(faceEditPath({ id: 'p1', status: 'ready' }, auto), '/teacher/photos/faces?photo=p1&face=f-auto');
  assert.equal(faceEditPath({ id: 'p1', status: 'published' }, notClass, '2026-12-24'), '/teacher/photos/faces?date=2026-12-24&photo=p1&face=f-none');
  assert.equal(faceEditPath({ id: 'p1', status: 'blurry' }, auto, '2026-12-24', 'child:c1'), '/teacher/photos/faces?date=2026-12-24&blurry=1&return=child%3Ac1&photo=p1&face=f-auto');
  assert.equal(faceEditPath({ id: 'p1', status: 'ready' }, ambig), '/teacher/photos/faces?photo=p1&face=f-q');

  const html = render({
    photos: [{ id: 'p1', status: 'ready', file_url: '/f', faces: [auto] }],
    start: 0,
    onClose: () => {},
    name: (id) => (id === 'c1' ? '라온' : ''),
  });
  assert.match(html, /얼굴이나 이름을 누르면 아이를 바꿀 수 있어요/);

  const readonlyHtml = render({
    photos: [{ id: 'p1', status: 'ready', file_url: '/f', faces: [auto] }],
    start: 0,
    onClose: () => {},
    name: () => '라온',
    editFaces: false,
  });
  assert.doesNotMatch(readonlyHtml, /얼굴이나 이름을 누르면 아이를 바꿀 수 있어요/);
});

test('[TEST] FacesV2는 이미 정해진 자동 확정 얼굴(미발송·발송 완료·지난 날)을 열어 다른 아이나 반 아이 아님으로 바꿀 수 있어요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import FacesV2 from '@/v2/live/FacesV2';
    export function render(path) {
      return renderToStaticMarkup(<MemoryRouter initialEntries={[path]}><FacesV2 /></MemoryRouter>);
    }
  `, {
    '@/api/consents': `export const useClassroomConsents = () => ({ data: [{ child_id: 'c1', complete: true }, { child_id: 'c2', complete: true }] });`,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({ items: [], review: [] });`,
    '@/api/feed': `export const usePhotoUrl = () => ({ data: 'blob:img' });`,
    '@tanstack/react-query': `export const useQueryClient = () => ({ invalidateQueries: () => {} }); export const useQuery = () => ({ data: globalThis.faceDay, isLoading: false, isError: false, refetch: async () => {} });`,
    '@/domain/agentNames': `export const AGENT = { photo: '포토 에이전트' };`,
    '@/v2/live/PhotoViewer': `export default () => null;`,
    '@/v2/live/Icons': `export const Back = () => null; export const Check = () => null;`,
    '@/v2/live/OnState': `export const OnState = ({ children, title }) => <div>{title}{children}</div>; export const LoadFail = OnState; export const Fail = OnState;`,
    '@/v2/live/media': `export const AiLine = ({ children }) => <p>{children}</p>; export const Face = () => null; export const KidGrid = () => null; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'cls1'; export const useKids = () => ({ data: [{ id: 'c1', display_name: '라온' }, { id: 'c2', display_name: '가온' }] });`,
  });

  globalThis.faceDay = {
    items: [
      {
        id: 'p1',
        status: 'ready',
        file_url: '/f1',
        faces: [{ id: 'f1', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [{ child_id: 'c1', percent: 98 }] }],
      },
      {
        id: 'p2',
        status: 'published',
        file_url: '/f2',
        faces: [{ id: 'f2', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: 't1', candidates: [] }],
      },
    ],
    review: [],
  };

  const readyHtml = render('/teacher/photos/faces?photo=p1&face=f1');
  assert.match(readyHtml, /사진 속 아이 바꾸기/);
  assert.match(readyHtml, /라온/);
  assert.match(readyHtml, /지금 붙은 이름/);
  assert.match(readyHtml, /반 아이가 아니에요/);
  assert.match(readyHtml, /다른 아이/);
  assert.doesNotMatch(readyHtml, /확인할 얼굴이 없어요/);

  const sentHtml = render('/teacher/photos/faces?date=2026-12-24&photo=p2&face=f2');
  assert.match(sentHtml, /사진 속 아이 바꾸기/);
  assert.match(sentHtml, /이미 가정에 보낸 사진이에요/);
  assert.match(sentHtml, /라온/);
  assert.match(sentHtml, /\/teacher\/photos\?date=2026-12-24/);

  const fromChildHtml = render('/teacher/photos/faces?return=child%3Ac1&photo=p1&face=f1');
  assert.match(fromChildHtml, /\/teacher\/child\?id=c1/);

  delete globalThis.faceDay;
});
