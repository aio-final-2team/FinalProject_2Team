import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 아이 앨범(ChildProfileV2)은 원 소식의 이 아이 사진도 함께 보여 주고, 성장 영상 카드에 쓸 사진 목록을 넘겨요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import ChildProfileV2 from '@/v2/parent/ChildProfileV2';
    export function render() {
      return renderToStaticMarkup(<MemoryRouter><ChildProfileV2 /></MemoryRouter>);
    }
  `, {
    '@tanstack/react-query': `export const useQuery = () => ({ data: undefined }); export const useQueryClient = () => ({ fetchQuery: async () => '' });`,
    '@/api/client': `export const api = async () => ({}); export const fetchBlobUrl = async () => '';`,
    '@/api/classPhotos': `export const onePerFile = (a) => a; export const useFamilyClassPhotos = () => ({ data: [{ id: 'cp1', classroom_id: 'cls1', taken_on: '2026-12-28', file_url: '/cp1', media_type: 'image/jpeg', size_bytes: 10, status: 'published' }] });`,
    '@/api/consents': `export const useConsents = () => ({ data: { items: [] } });`,
    '@/api/feed': `
      export const MAX_PHOTOS = 10;
      export const useAlbum = (lane) => {
        if (lane?.kind === 'class') return { data: [{ id: 'cl1', post_id: 'p1', media_type: 'image/jpeg', size_bytes: 10, created_at: '2026-12-27T09:00:00+09:00', file_url: '/cl1' }], isPending: false, isError: false, refetch: async () => {} };
        if (lane?.kind === 'org') return { data: [{ id: 'og1', post_id: 'p2', media_type: 'image/jpeg', size_bytes: 10, created_at: '2026-12-20T09:00:00+09:00', file_url: '/og1' }, { id: 'og2', post_id: 'p3', media_type: 'image/jpeg', size_bytes: 10, created_at: '2026-12-25T09:00:00+09:00', file_url: '/og2' }], isPending: false, isError: false, refetch: async () => {} };
        return { data: [], isPending: false, isError: false, refetch: async () => {} };
      };
    `,
    '@/api/staff': `export const kstDate = () => '2026-12-24'; export const kstDay = (iso) => iso.slice(0, 10);`,
    '@/components/AuthPhoto': `export const AuthPhoto = ({ photo }) => <img src={photo.file_url} alt="" />;`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = true;`,
    '@/domain/notes': `export const nameI = (n) => n + '이';`,
    '@/features/feed/GrowthVideoCard': `export const GrowthVideoCard = () => null; export const videoSourcePhotos = () => [];`,
    '@/app/session': `export const useSession = () => ({ user: { id: 'u1', org_id: 'org1' } });`,
    '@/v2/parent/ComposeV2': `export const ComposeV2 = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const Ic = { back: null, chev: null };`,
    '@/v2/parent/data': `export const md = (d) => d; export const useChild = () => ({ child: { id: 'c1', display_name: '가온', classroom_id: 'cls1', classroom_name: '별빛반' }, kids: [] });`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <div>{children}</div>;`,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/TabRow': `export const TabRow = ({ children }) => <div>{children}</div>;`,
    '@/v2/parent/PhotoZoom': `export default () => null;`,
  });

  const html = render();
  // 반 소식 1 + 원 소식 2 + 선생님이 보낸 반 사진 1 = 4장 모두 앨범에 보인다
  assert.match(html, /가온이 사진 4장/);
  assert.match(html, /src="\/og1"/);
  assert.match(html, /src="\/og2"/);
  assert.match(html, /src="\/cl1"/);
  assert.match(html, /src="\/cp1"/);
});

test('[TEST] GrowthVideoCard는 2장뿐일 때 부족 사유와 잠금을 보여 주고, 만든 뒤에는 어떤 사진으로 만들었는지 보여 줘요', async () => {
  const { render, videoSourcePhotos } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { GrowthVideoCard, videoSourcePhotos } from '@/features/feed/GrowthVideoCard';
    export { videoSourcePhotos };
    export function render(props) {
      return renderToStaticMarkup(<GrowthVideoCard {...props} />);
    }
  `, {
    '@tanstack/react-query': `
      export const useQuery = ({ queryKey }) => {
        if (queryKey[0] === 'growth-videos') return { data: { items: globalThis.madeVideo ? [globalThis.madeVideo] : [] }, isPending: false, isError: false };
        return { data: globalThis.madeVideo, isPending: false, isError: false };
      };
      export const useMutation = () => ({ isPending: false, isError: false, error: null, mutate: () => {} });
    `,
    '@/api/client': `export const api = async () => ({}); export const fetchBlobUrl = async () => '';`,
    '@/api/staff': `export const kstDay = (iso) => iso.slice(0, 10);`,
    '@/components/AuthPhoto': `export const AuthPhoto = ({ photo, alt = '' }) => <img src={photo.file_url} alt={alt} />;`,
    '@/components/Button': `export const Button = ({ children, disabled }) => <button disabled={disabled}>{children}</button>;`,
    '@/domain/notes': `export const nameI = (n) => n + '이';`,
  });

  // 최신 12장 골라 오래된 순으로 정렬
  const ordered = videoSourcePhotos(
    [{ id: 'cl1', file_url: '/cl1', created_at: '2026-12-27T09:00:00+09:00', media_type: 'image/jpeg' }],
    [
      { id: 'og1', file_url: '/og1', created_at: '2026-12-18T09:00:00+09:00', media_type: 'image/jpeg' },
      { id: 'og2', file_url: '/og2', created_at: '2026-12-28T09:00:00+09:00', media_type: 'image/jpeg' },
    ],
  );
  assert.deepEqual(ordered.map((p) => [p.file_url, p.lane]), [
    ['/og1', 'org'],
    ['/cl1', 'class'],
    ['/og2', 'org'],
  ]);

  // 1) 2장뿐이면 만들 수 없고 이유를 설명한다
  globalThis.madeVideo = null;
  const twoHtml = render({
    childId: 'c1',
    viewerId: 'u1',
    childName: '가온',
    sourcePhotos: ordered.slice(0, 2),
    albumCount: 4,
  });
  assert.match(twoHtml, /2장이라 3장 이상/);
  assert.match(twoHtml, /우리 반에 올리기/);
  assert.match(twoHtml, /<button disabled="">성장 영상 만들기<\/button>/);

  // 2) 3장이면 들어갈 사진 출처(날짜·우리 반/원 소식)를 미리 보여 준다
  const threeHtml = render({
    childId: 'c1',
    viewerId: 'u1',
    childName: '가온',
    sourcePhotos: ordered,
    albumCount: 4,
  });
  assert.match(threeHtml, /3장으로 만들 수 있어요/);
  assert.match(threeHtml, /12\/18[\s\S]*?원 소식/);
  assert.match(threeHtml, /12\/27[\s\S]*?우리 반/);
  assert.match(threeHtml, /12\/28[\s\S]*?원 소식/);
  assert.match(threeHtml, /<button>성장 영상 만들기<\/button>/);

  // 3) 이미 만든 영상이 있으면 서버가 내려 준 사용 사진 출처를 보여 준다
  globalThis.madeVideo = {
    id: 'v1',
    child_id: 'c1',
    status: 'done',
    created_at: '2026-12-30T01:00:00Z',
    size_bytes: 1000,
    error: null,
    file_url: '/api/v1/growth-videos/v1/file',
    photos: ordered,
  };
  const doneHtml = render({
    childId: 'c1',
    viewerId: 'u1',
    childName: '가온',
    sourcePhotos: ordered,
    albumCount: 4,
  });
  assert.match(doneHtml, /소식 사진 3장으로 만든 영상이에요/);
  assert.match(doneHtml, /12\/18[\s\S]*?원 소식/);
  assert.match(doneHtml, /12\/27[\s\S]*?우리 반/);

  delete globalThis.madeVideo.photos;
  const legacy = render({ childId: 'c1', viewerId: 'u1', childName: '가온' });
  assert.match(legacy, /영상 보기/);
  assert.match(legacy, /사용한 사진 목록을 확인할 수 없어요/);
  delete globalThis.madeVideo;
});
