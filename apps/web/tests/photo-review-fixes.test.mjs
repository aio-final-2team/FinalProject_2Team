import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 1·2·9·10(나)번: FacesV2는 발송·모르는 얼굴·보낸 알림장·옮긴 아이·지워진 얼굴을 사실대로 안내해요', async () => {
  const { render, completionSummary } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import FacesV2, { completionSummary } from '@/v2/live/FacesV2';
    export { completionSummary };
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
    '@/v2/live/OnState': `export const OnState = ({ children, title, sub, mood }) => <div data-mood={mood}><h2>{title}</h2>{sub && <p>{sub}</p>}{children}</div>; export const LoadFail = OnState; export const Fail = OnState;`,
    '@/v2/live/media': `export const AiLine = ({ children, tone }) => <p data-tone={tone ?? ''}>{children}</p>; export const Face = ({ name }) => <span>{name}</span>; export const KidGrid = () => null; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'cls1'; export const useKids = () => ({ data: [{ id: 'c1', display_name: '라온' }, { id: 'c2', display_name: '가온' }] });`,
  });

  globalThis.faceDay = {
    items: [
      // 1번: 이미 보낸 사진
      {
        id: 'p-sent', status: 'published', file_url: '/f1',
        faces: [{ id: 'f1', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [] }],
      },
      // 2번: 이미 보낸 사진 + 모르는 얼굴 남아 있음
      {
        id: 'p-unsettled', status: 'published', file_url: '/f2',
        faces: [
          { id: 'f2a', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [] },
          { id: 'f2b', box: [100, 10, 180, 90], decision: 'unknown', child_id: null, decided_by: null, decided_at: null, candidates: [] },
        ],
      },
      // 9번: 다른 반으로 옮긴 아이 / 퇴소·철회로 지워진 얼굴
      {
        id: 'p-edge', status: 'ready', file_url: '/f3',
        faces: [
          { id: 'f-moved', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c-moved', decided_by: null, candidates: [] },
          { id: 'f-erased', box: [100, 10, 180, 90], decision: 'unknown', child_id: null, decided_by: null, decided_at: '2026-12-29T00:00:00Z', candidates: [] },
        ],
      },
      // 10(나): 미발송이지만 보낸 알림장 대표 사진
      {
        id: 'p-note', status: 'ready', sent_in_note: true, file_url: '/f4',
        faces: [{ id: 'f-note', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [] }],
      },
    ],
    review: [],
  };

  // 1번: 발송 사진은 소식·성장 영상 미변경 사실을 숨기지 않고, 단정적 거짓 안내를 하지 않는다
  const sentHtml = render('/teacher/photos/faces?photo=p-sent&face=f1');
  assert.doesNotMatch(sentHtml, /앞서 보던 집에서는 보이지 않고/);
  assert.match(sentHtml, /소식에 이미 올린|자동으로 바뀌지 않아요/);

  // 2번: 모르는 얼굴이 남아 있으면 반 모든 가정에 계속 보인다고 알린다
  const unsettledHtml = render('/teacher/photos/faces?photo=p-unsettled&face=f2a');
  assert.match(unsettledHtml, /모르는 얼굴/);
  assert.match(unsettledHtml, /처음 보낸 가정과 지금 이름을 붙인 아이 가정에 계속 보일 수 있어요/);

  // 9번: 반을 옮긴 아이는 빈 칸이나 미동의 안내가 아니라 '다른 반으로 옮긴 아이'로 보인다
  const movedHtml = render('/teacher/photos/faces?photo=p-edge&face=f-moved');
  assert.match(movedHtml, /다른 반으로 옮긴 아이/);
  assert.doesNotMatch(movedHtml, /얼굴 찾기에 동의하지 않아/);

  // 9번: 지워진 얼굴은 확정 화면 대신 지워진 얼굴 안내를 보인다
  const erasedHtml = render('/teacher/photos/faces?photo=p-edge&face=f-erased');
  assert.match(erasedHtml, /지워진 얼굴/);
  assert.doesNotMatch(erasedHtml, /이 아이로 확정하기/);

  // 10(나): 미발송 사진이라도 보낸 알림장 대표 사진이면 안내한다
  const noteHtml = render('/teacher/photos/faces?photo=p-note&face=f-note');
  assert.match(noteHtml, /보낸 알림장 대표 사진/);

  // 7번: return=photos:notes 경로는 사진 화면의 return=notes로 돌려보낸다
  const returnNotesHtml = render('/teacher/photos/faces?return=photos%3Anotes&date=2026-12-24&photo=p-sent&face=f1');
  assert.match(returnNotesHtml, /href="\/teacher\/photos\?return=notes&amp;date=2026-12-24"/);

  // 1·2·10(나)번 완료 요약 계산 검증
  const withCopies = completionSummary({
    photoPublished: true,
    result: {
      photo_id: 'p-sent', face_id: 'f1', child_id: 'c2',
      sent_audience_count: 1, has_unsettled_faces: false, sent_in_note: false,
      remaining_copies: { org_posts: [{ post_id: 'post-1', lane: 'org', created_at: '2026-12-30T01:00:00Z' }], class_post_count: 1, growth_video_count: 1 },
    },
  });
  assert.equal(withCopies.orgPosts.length, 1);
  assert.equal(withCopies.orgPosts[0].post_id, 'post-1');
  assert.equal(withCopies.classPostCount, 1);
  assert.equal(withCopies.growthVideoCount, 1);

  const unsettledDone = completionSummary({
    photoPublished: true,
    result: {
      photo_id: 'p-unsettled', face_id: 'f2a', child_id: 'c2',
      sent_audience_count: 3, has_unsettled_faces: true, sent_in_note: false,
      remaining_copies: { org_posts: [], class_post_count: 0, growth_video_count: 0 },
    },
  });
  assert.match(unsettledDone.sub, /모르는 얼굴/);
  assert.match(unsettledDone.sub, /처음 보낸 가정과 지금 이름을 붙인 아이 가정에 계속 보일 수 있어요/);
  assert.doesNotMatch(unsettledDone.sub, /바뀐 아이 가정에 맞게 바로 반영/);

  const removedDone = completionSummary({
    photoPublished: true,
    result: {
      photo_id: 'p-sent', face_id: 'f1', child_id: null,
      sent_audience_count: 0, has_unsettled_faces: false, sent_in_note: false,
      remaining_copies: { org_posts: [], class_post_count: 0, growth_video_count: 0 },
    },
  });
  assert.match(removedDone.sub, /보낸 가정에서 보이지 않게 내려갔어요/);

  const legacyDone = completionSummary({ photoPublished: true, result: { photo_id: 'p', face_id: 'f', child_id: 'c2' } });
  assert.match(legacyDone.sub, /반영 여부는 다시 확인해 주세요/);
  assert.doesNotMatch(legacyDone.sub, /반영했어요/);
  delete globalThis.faceDay;
});

test('[TEST] 3번: FacesV2 대기열은 저장 뒤 쿼리가 줄어도 진행 숫자와 완료 상태를 유지해요', async () => {
  const { queueProgress } = await fixture(`
    export { queueProgress } from '@/v2/live/FacesV2';
  `, {
    '@/api/consents': `export const useClassroomConsents = () => ({});`,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({});`,
    '@/api/feed': `export const usePhotoUrl = () => ({});`,
    '@tanstack/react-query': `export const useQueryClient = () => ({}); export const useQuery = () => ({});`,
    '@/domain/agentNames': `export const AGENT = { photo: '포토 에이전트' };`,
    '@/v2/live/PhotoViewer': `export default () => null;`,
    '@/v2/live/Icons': `export const Back = () => null; export const Check = () => null;`,
    '@/v2/live/OnState': `export const OnState = () => null; export const LoadFail = () => null; export const Fail = () => null;`,
    '@/v2/live/media': `export const AiLine = () => null; export const Face = () => null; export const KidGrid = () => null; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'cls1'; export const useKids = () => ({});`,
  });

  // 3개 중 1개 확정 후 서버 목록에서 f1이 사라져도 3개 중 1개 확인 유지
  assert.deepEqual(queueProgress(2, 1), { total: 3, doneCount: 1, completed: false });
  // 마지막 얼굴까지 확정 후 목록이 0개가 돼도 completed=true(얼굴 확인을 마쳤어요)
  assert.deepEqual(queueProgress(0, 3), { total: 3, doneCount: 3, completed: true });
  // 처음부터 확인할 얼굴이 없으면 completed=false(확인할 얼굴이 없어요)
  assert.deepEqual(queueProgress(0, 0), { total: 0, doneCount: 0, completed: false });
});

test('[TEST] 4·6번: 앨범 오류 시 성장 영상 버튼을 오잠금하지 않고, 같은 반 형제의 선생님 사진은 아이별로 갈라요', async () => {
  const { renderProfile, renderCard, photoForChild } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import ChildProfileV2, { photoForChild } from '@/v2/parent/ChildProfileV2';
    import { GrowthVideoCard } from '@/features/feed/GrowthVideoCard';
    export { photoForChild };
    export function renderProfile() {
      return renderToStaticMarkup(<MemoryRouter><ChildProfileV2 /></MemoryRouter>);
    }
    export function renderCard(props) {
      return renderToStaticMarkup(<GrowthVideoCard {...props} />);
    }
  `, {
    '@tanstack/react-query': `
      export const useQuery = ({ queryKey }) => {
        if (queryKey[0] === 'growth-videos') return { data: { items: [] }, isPending: false, isError: false };
        return { data: undefined, isPending: false, isError: false };
      };
      export const useMutation = () => ({ isPending: false, isError: false, error: null, mutate: () => {} });
      export const useQueryClient = () => ({ fetchQuery: async () => '' });
    `,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({}); export const fetchBlobUrl = async () => '';`,
    '@/api/classPhotos': `export const onePerFile = (a) => a; export const useFamilyClassPhotos = () => ({ data: [{ id: 'cp-sib2', classroom_id: 'cls1', child_ids: ['sib2'], taken_on: '2026-12-28', file_url: '/cp-sib2', media_type: 'image/jpeg', size_bytes: 10, status: 'published' }] });`,
    '@/api/consents': `export const useConsents = () => ({ data: { items: [] } });`,
    '@/api/feed': `
      export const MAX_PHOTOS = 10;
      export const useAlbum = (lane) => ({ data: [], isPending: false, isError: lane?.kind === 'org', refetch: async () => {} });
    `,
    '@/api/staff': `export const kstDate = () => '2026-12-24'; export const kstDay = (iso) => iso.slice(0, 10);`,
    '@/components/AuthPhoto': `export const AuthPhoto = ({ photo }) => <img src={photo.file_url} alt="" />;`,
    '@/components/Button': `export const Button = ({ children, disabled }) => <button disabled={disabled}>{children}</button>;`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = true;`,
    '@/domain/notes': `export const nameI = (n) => n + '이';`,
    '@/app/session': `export const useSession = () => ({ user: { id: 'u1', org_id: 'org1' } });`,
    '@/v2/parent/ComposeV2': `export const ComposeV2 = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const Ic = { back: null, chev: null };`,
    '@/v2/parent/data': `export const md = (d) => d; export const useChild = () => ({ child: { id: 'sib1', display_name: '하늘', classroom_id: 'cls1', classroom_name: '별빛반' }, kids: [{ id: 'sib1', display_name: '하늘' }, { id: 'sib2', display_name: '노을' }] });`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <div>{children}</div>;`,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/TabRow': `export const TabRow = ({ children }) => <div>{children}</div>;`,
    '@/v2/parent/PhotoZoom': `export default () => null;`,
  });

  // 4번: sourceError일 때 0장 거짓 안내 및 버튼 잠금을 하지 않고 다시 불러오기 안내를 보여 준다
  const errHtml = renderCard({
    childId: 'sib1', viewerId: 'u1', childName: '하늘',
    sourcePhotos: undefined, sourceLoading: false, sourceError: true, onRetrySources: () => {}, albumCount: 0,
  });
  assert.doesNotMatch(errHtml, /0장이라 3장 이상/);
  assert.match(errHtml, /다시 불러오기/);
  assert.match(errHtml, /<button>성장 영상 만들기<\/button>/);

  // 6번: 같은 반 형제의 선생님 사진은 child_ids에 포함된 아이에게만 보인다
  const sib1 = { id: 'sib1', classroom_id: 'cls1' };
  const sib2 = { id: 'sib2', classroom_id: 'cls1' };
  const onlySib2 = { classroom_id: 'cls1', child_ids: ['sib2'] };
  const both = { classroom_id: 'cls1', child_ids: ['sib1', 'sib2'] };
  const legacyNoIds = { classroom_id: 'cls1' };
  assert.equal(photoForChild(onlySib2, sib1), false);
  assert.equal(photoForChild(onlySib2, sib2), true);
  assert.equal(photoForChild(both, sib1), true);
  assert.equal(photoForChild(legacyNoIds, sib1), true);
  assert.equal(photoForChild({ classroom_id: 'cls1', child_ids: null }, sib1), true);
  assert.equal(photoForChild({ classroom_id: 'cls1', child_ids: [] }, sib1), false);
  assert.equal(photoForChild({ classroom_id: 'other', child_ids: null }, sib1), false);

  // ChildProfileV2 렌더에서도 sib2의 선생님 사진은 sib1 앨범에 나오지 않는다
  const profileHtml = renderProfile();
  assert.doesNotMatch(profileHtml, /\/cp-sib2/);
});

test('[TEST] 5·9번: PhotoViewer는 이전/다음 버튼이 사진 위를 덮지 않고, 옮긴 아이와 지워진 얼굴을 구분해 그려요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import PhotoViewer from '@/v2/live/PhotoViewer';
    export function render(props) {
      return renderToStaticMarkup(<MemoryRouter><PhotoViewer {...props} /></MemoryRouter>);
    }
  `, {
    '@/api/feed': `export const usePhotoUrl = () => ({ data: 'blob:photo' });`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
  });

  // 5번: 여러 장일 때 이전/다음 화살표가 position:absolute로 사진 위에 겹쳐 있지 않다
  const multiHtml = render({
    photos: [
      { id: 'p1', status: 'ready', file_url: '/f1', faces: [] },
      { id: 'p2', status: 'ready', file_url: '/f2', faces: [] },
    ],
    start: 1,
    onClose: () => {},
    name: () => '',
  });
  assert.match(multiHtml, /aria-label="이전 사진"/);
  assert.doesNotMatch(multiHtml, /aria-label="이전 사진"[^>]*position:absolute/);

  // 9번: 지워진 얼굴만 있는 사진에는 이름 바꾸기 안내가 뜨지 않는다
  const erasedOnlyHtml = render({
    photos: [{
      id: 'p1', status: 'ready', file_url: '/f1',
      faces: [{ id: 'f1', box: [10, 10, 90, 90], child_id: null, decision: 'unknown', decided_by: null, decided_at: '2026-12-29T00:00:00Z' }],
    }],
    start: 0,
    onClose: () => {},
    name: () => '',
  });
  assert.doesNotMatch(erasedOnlyHtml, /얼굴이나 이름을 누르면 아이를 바꿀 수 있어요/);
});

test('[TEST] 10(가)번: videoSourcePhotos는 같은 밀리초 안의 마이크로초와 UUID 순서를 서버와 같게 정렬해요', async () => {
  const { videoSourcePhotos } = await fixture(`
    export { videoSourcePhotos } from '@/features/feed/GrowthVideoCard';
  `, {
    '@tanstack/react-query': `export const useMutation = () => ({}); export const useQuery = () => ({});`,
    '@/api/client': `export const api = async () => ({}); export const fetchBlobUrl = async () => '';`,
    '@/api/staff': `export const kstDay = (iso) => iso.slice(0, 10);`,
    '@/components/AuthPhoto': `export const AuthPhoto = () => null;`,
    '@/components/Button': `export const Button = () => null;`,
    '@/domain/notes': `export const nameI = (n) => n;`,
  });

  // 13장: 11장은 더 최신이고, 12번째 경계에 같은 밀리초(123ms) 안에서 마이크로초가 다른 두 장이 걸린다
  const newer = Array.from({ length: 11 }, (_, i) => ({
    id: `00000000-0000-0000-0000-0000000000${String(i + 20).padStart(2, '0')}`,
    file_url: `/n${i}`,
    created_at: `2026-12-30T02:00:${String(i).padStart(2, '0')}.000000Z`,
    media_type: 'image/jpeg',
  }));
  // id는 microOlder가 더 크지만(f... > a...), 마이크로초는 microNewer(.123900)가 더 최신!
  const microOlder = {
    id: 'ffffffff-0000-0000-0000-000000000001',
    file_url: '/micro-older',
    created_at: '2026-12-30T01:00:00.123100Z',
    media_type: 'image/jpeg',
  };
  const microNewer = {
    id: 'aaaaaaaa-0000-0000-0000-000000000001',
    file_url: '/micro-newer',
    created_at: '2026-12-30T01:00:00.123900Z',
    media_type: 'image/jpeg',
  };

  const result = videoSourcePhotos([...newer, microOlder, microNewer], []);
  assert.equal(result.length, 12);
  // 오래된 순의 첫 장(12장 경계)은 microNewer여야 하고, microOlder는 잘려야 한다
  assert.equal(result[0].file_url, '/micro-newer');
  assert.equal(result.some((p) => p.file_url === '/micro-older'), false);
});

test('[TEST] 8번: NotesFlowV2는 빈 photo_ids 모순 문구를 내지 않고, 사진 상태 변경을 감지해요', async () => {
  const { suggestedPhotoCounts, photoPickState, isPickStale } = await fixture(`
    export { suggestedPhotoCounts, photoPickState, isPickStale } from '@/v2/live/NotesFlowV2';
  `, {
    '@/components/Toast': `export const useToast = () => () => {};`,
    '@/domain/agentNames': `export const AGENT = { photo: '포토 에이전트', note: '알림장 에이전트' };`,
    '@/v2/live/OnState': `export const OnState = () => null; export const LoadFail = () => null; export const Fail = () => null;`,
    '@/v2/live/RecordSheet': `export default () => null;`,
    '@/v2/live/HomeParts': `export const AddButton = () => null;`,
    '@tanstack/react-query': `export const useMutation = () => ({}); export const useQuery = () => ({}); export const useQueryClient = () => ({});`,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({});`,
    '@/api/notes': `export const clearInputId = () => {}; export const fetchNotes = async () => []; export const loadInputId = () => null; export const notesQueryOptions = () => ({ queryKey: [] }); export const replaceNote = (n) => n; export const saveInputId = () => {};`,
    '@/api/care': `export const careDay = () => ''; export const useCareRequests = () => ({});`,
    '@/api/feed': `export const usePhotoUrl = () => ({});`,
    '@/app/session': `export const useSession = () => ({});`,
    '@/v2/live/Icons': `export const Back = () => null;`,
    '@/v2/live/media': `export const AiLine = () => null; export const EditField = () => null; export const lenOf = (s) => s.length; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'c'; export const useKids = () => ({});`,
    '@/v2/live/SentNotesV2': `export const CommonNote = () => null; export const noteDifferences = () => ({}); export const NotePreview = () => null; export const sharedNote = () => null; export const hasPersonalDiff = () => false;`,
    '@/v2/live/ThreadActions': `export const Sheet = () => null;`,
  });

  // 빈 photo_ids일 때 used=0, left=2 (모순 없음)
  assert.deepEqual(
    suggestedPhotoCounts(['p1', 'p2'], [{ photo_ids: [] }], []),
    { used: 0, left: 2, skippedCount: 0 },
  );
  // 삭제된 사진이 acts에 남아 있어도 eligible과 교차해 used가 eligible을 넘지 않는다
  assert.deepEqual(
    suggestedPhotoCounts(['p2'], [{ photo_ids: ['p1', 'p2'] }], []),
    { used: 1, left: 0, skippedCount: 0 },
  );

  // no_children 확인/취소·사진 삭제·추가·제외 사진 얼굴 확인 모두 stale 감지
  const baseData = {
    items: [
      { id: 'p1', status: 'ready', file_url: '/p1', faces: [] },
      { id: 'p2', status: 'ready', file_url: '/p2', faces: [{ id: 'f2', child_id: null, decision: 'ambiguous', decided_by: null }] },
    ],
    no_children: [],
  };
  const skipped = [{ photo_id: 'p1', reason: '확인' }, { photo_id: 'p2', reason: '확인' }];
  const state0 = photoPickState(baseData, ['p1', 'p2'], skipped);
  const saved = { acts: [], picked: [0], photos: ['p1', 'p2'], photoState: state0, skipped };

  assert.equal(isPickStale(saved, ['p1', 'p2'], state0), false);
  // p1을 아이 없음으로 확인함 → stale
  const afterNoChildren = photoPickState({ ...baseData, no_children: ['p1'] }, ['p1', 'p2'], skipped);
  assert.equal(isPickStale(saved, ['p1', 'p2'], afterNoChildren), true);
  // p2의 얼굴을 확정함 → stale
  const afterFace = photoPickState({
    ...baseData,
    items: [baseData.items[0], { id: 'p2', status: 'ready', file_url: '/p2', faces: [{ id: 'f2', child_id: 'c1', decision: 'auto', decided_by: 't1' }] }],
  }, ['p1', 'p2'], skipped);
  assert.equal(isPickStale(saved, ['p1', 'p2'], afterFace), true);
  // 사진 삭제됨 → stale
  const afterDelete = photoPickState({ items: [baseData.items[0]], no_children: [] }, ['p1'], skipped);
  assert.equal(isPickStale(saved, ['p1'], afterDelete), true);
});
