import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 2번: teacherPhotosOn과 학부모 홈 오늘 사진은 같은 반 형제 중 고른 아이의 사진만 보여 줘요', async () => {
  const { teacherPhotosOn } = await fixture(`export { teacherPhotosOn } from '@/v2/parent/teacherPhotos';`);
  const DAY = '2026-12-30';
  const p = (id, extra = {}) => ({
    id, classroom_id: 'star', taken_on: DAY, file_url: `/f/${id}`,
    media_type: 'image/jpeg', size_bytes: 1, status: 'published', ...extra,
  });
  const ids = (list) => list.map((x) => x.id);

  const all = [
    p('only-sib2', { child_ids: ['sib2'] }),
    p('only-sib1', { child_ids: ['sib1'] }),
    p('class-wide', { child_ids: ['sib1', 'sib2'] }),
    p('legacy-no-ids'),
    p('other-day', { taken_on: '2026-12-29', child_ids: ['sib1'] }),
  ];

  // 고른 아이(sib1)에는 sib2 단독 사진이 나오지 않고, sib1 사진과 모두에게 보낸 사진만 나온다
  assert.deepEqual(ids(teacherPhotosOn(all, 'star', DAY, 'sib1')), ['only-sib1', 'class-wide', 'legacy-no-ids']);
  assert.deepEqual(ids(teacherPhotosOn(all, 'star', DAY, 'sib2')), ['only-sib2', 'class-wide', 'legacy-no-ids']);
  // 기존 3인자 호출도 호환 유지
  assert.deepEqual(ids(teacherPhotosOn(all, 'star', DAY)), ['only-sib2', 'only-sib1', 'class-wide', 'legacy-no-ids']);

  assert.deepEqual(ids(teacherPhotosOn([p('null', { child_ids: null }), p('empty', { child_ids: [] })], 'star', DAY, 'sib1')), ['null']);

  // HomeV2 렌더에서도 형제(sib2) 단독 사진은 sib1의 오늘 홈에 뜨지 않는다
  const { renderHome } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import HomeV2 from '@/v2/parent/HomeV2';
    export function renderHome() {
      return renderToStaticMarkup(<MemoryRouter><HomeV2 /></MemoryRouter>);
    }
  `, {
    '@tanstack/react-query': `export const useInfiniteQuery = (opts) => { if (globalThis.homePastQueryKeys) globalThis.homePastQueryKeys.push(opts?.queryKey); return { data: globalThis.homePastPages ? { pages: globalThis.homePastPages } : undefined, isPending: false, isError: false, hasNextPage: false, isFetching: false, fetchNextPage: () => {}, refetch: () => {} }; }; export const useQueryClient = () => ({ setQueryData: () => {} });`,
    '@/api/client': `export const api = async () => ({});`,
    '@/api/notifications': `export const useNotifications = () => ({ data: { items: [] } });`,
    '@/api/classPhotos': `export const useFamilyClassPhotos = () => ({ data: globalThis.homePhotos });`,
    '@/api/staff': `export const kstDate = () => '2026-12-30';`,
    '@/lib/kstToday': `export const useKstToday = () => '2026-12-30';`,
    '@/components/AuthPhoto': `export const AuthPhoto = ({ photo }) => <img src={photo.file_url} alt="" />;`,
    '@/components/Brand': `export const Buddy = () => null; export const MainLogo = () => null;`,
    '@/domain/notes': `export const dateLabel = () => '12월 30일'; export const nameI = (n) => n + '이'; export const noMd = (s) => s;`,
    '@/v2/parent/ParentV2Layout': `export const Ic = { bell: null, video: null, chev: null };`,
    '@/v2/parent/Todo': `export const TodayTodo = ({ note, afterNote }) => <div>{note}{afterNote}</div>; export const useKidPrefix = () => () => '';`,
    '@/v2/parent/data': `export const hm = () => ''; export const noteItem = (n, k) => n?.content?.items?.find((i) => i.key === k)?.value ?? ''; export const useBus = () => ({ data: null }); export const useChild = () => ({ me: { isPending: false, isError: false }, today: { isPending: false, isError: false }, child: globalThis.homeChild, day: '2026-12-30', note: null }); export const useTodayBooking = () => null; export const useTodayRequests = () => ({ reqs: { isPending: false, failureCount: 0 }, consult: null });`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <div>{children}</div>;`,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/BusLine': `export const BusCard = () => null;`,
  });

  const prevMatchMedia = Object.getOwnPropertyDescriptor(globalThis, 'matchMedia');
  const setWide = (matches) => {
    globalThis.matchMedia = (q) => ({ matches: q.includes('1024px') ? matches : false });
  };
  try {
    setWide(false);
    globalThis.homePastQueryKeys = [];
    globalThis.homeChild = { id: 'sib1', display_name: '하늘', classroom_id: 'star', classroom_name: '별빛반' };
    globalThis.homePhotos = [p('only-sib2', { child_ids: ['sib2'] })];
    const htmlSib1 = renderHome();
    assert.match(htmlSib1, /aria-expanded="false"/);
    assert.doesNotMatch(htmlSib1, /선생님이 사진/);
    assert.doesNotMatch(htmlSib1, /\/f\/only-sib2/);

    globalThis.homePhotos = [p('only-sib2', { child_ids: ['sib2'] }), p('class-wide', { child_ids: ['sib1', 'sib2'] })];
    const htmlWithShared = renderHome();
    assert.match(htmlWithShared, /선생님이 사진 1장을 올렸어요/);
    assert.match(htmlWithShared, /\/f\/class-wide/);
    assert.doesNotMatch(htmlWithShared, /\/f\/only-sib2/);

    globalThis.homePhotos = [p('legacy-null', { child_ids: null })];
    assert.match(renderHome(), /\/f\/legacy-null/);
    globalThis.homePhotos = [p('empty', { child_ids: [] })];
    assert.doesNotMatch(renderHome(), /\/f\/empty/);

    // #974 웹(1280px) 지난 알림장 펼침과 E968 아이별 오늘 사진 필터가 함께 유지된다
    setWide(true);
    globalThis.homePastPages = [{
      items: [
        {
          id: 'pn-sib1', child_id: 'sib1', note_date: '2026-12-29', sent_at: '2026-12-29T07:00:00Z',
          content: { items: [{ key: 'child', value: '[TEST] 하늘이 지난 알림장' }] },
        },
        {
          id: 'pn-sib2', child_id: 'sib2', note_date: '2026-12-29', sent_at: '2026-12-29T07:00:00Z',
          content: { items: [{ key: 'child', value: '[TEST] 노을이 지난 알림장' }] },
        },
      ],
    }];

    globalThis.homeChild = { id: 'sib1', display_name: '하늘', classroom_id: 'star', classroom_name: '별빛반' };
    globalThis.homePhotos = [p('only-sib2', { child_ids: ['sib2'] }), p('class-wide', { child_ids: ['sib1', 'sib2'] })];
    const htmlWideSib1 = renderHome();
    assert.match(htmlWideSib1, /aria-expanded="true"/);
    assert.match(htmlWideSib1, /하늘이 지난 알림장/);
    assert.doesNotMatch(htmlWideSib1, /노을이 지난 알림장/);
    assert.match(htmlWideSib1, /선생님이 사진 1장을 올렸어요/);
    assert.match(htmlWideSib1, /\/f\/class-wide/);
    assert.doesNotMatch(htmlWideSib1, /\/f\/only-sib2/);
    assert.deepEqual(globalThis.homePastQueryKeys.at(-1), ['parent-notes', 'history', 'sib1', '2026-12-30']);

    globalThis.homeChild = { id: 'sib2', display_name: '노을', classroom_id: 'star', classroom_name: '별빛반' };
    globalThis.homePhotos = [p('only-sib1', { child_ids: ['sib1'] }), p('only-sib2', { child_ids: ['sib2'] })];
    const htmlWideSib2 = renderHome();
    assert.match(htmlWideSib2, /aria-expanded="true"/);
    assert.match(htmlWideSib2, /노을이 지난 알림장/);
    assert.doesNotMatch(htmlWideSib2, /하늘이 지난 알림장/);
    assert.match(htmlWideSib2, /선생님이 사진 1장을 올렸어요/);
    assert.match(htmlWideSib2, /\/f\/only-sib2/);
    assert.doesNotMatch(htmlWideSib2, /\/f\/only-sib1/);
    assert.deepEqual(globalThis.homePastQueryKeys.at(-1), ['parent-notes', 'history', 'sib2', '2026-12-30']);
  } finally {
    if (prevMatchMedia) Object.defineProperty(globalThis, 'matchMedia', prevMatchMedia);
    else delete globalThis.matchMedia;
    delete globalThis.homeChild;
    delete globalThis.homePhotos;
    delete globalThis.homePastPages;
    delete globalThis.homePastQueryKeys;
  }
});


test('[TEST] 3번: FacesV2 돌아가기는 앞 화면에서 넘어왔을 때만 history.back(-1)로 스택 중복을 막아요', async () => {
  const { canPopToBack } = await fixture(`export { canPopToBack } from '@/v2/live/FacesV2';`, {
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

  assert.equal(canPopToBack({ from: '/teacher/child?id=c1' }, '/teacher/child?id=c1', 1), false);
  // 직접 URL 진입이나 idx<=0이면 pop 하지 않고 replace fallback
  assert.equal(canPopToBack(null, '/teacher/photos', 1), false);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos' }, '/teacher/photos', 0), false);

  // 사진·알림장 경유 사진·아이·알림장 활동 화면에서 넘어온 경우 pop
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos' }, '/teacher/photos', 2), true);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos' }, '/teacher/photos?date=2026-12-24', 2), true);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos?return=notes' }, '/teacher/photos?return=notes&date=2026-12-24', 2), true);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos' }, '/teacher/photos?step=destination', 2), true);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/child?id=c1' }, '/teacher/child?id=c1', 2), true);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/notes?step=activity' }, '/teacher/notes?step=activity', 2), true);

  // 경로·return·아이가 다르면 pop 하지 않는다
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/photos' }, '/teacher/photos?return=notes', 2), false);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/child?id=c1' }, '/teacher/child?id=c2', 2), false);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/home' }, '/teacher/photos', 1), false);
  assert.equal(canPopToBack({ photoFaceEntry: 'push', from: '/teacher/notes' }, '/teacher/notes?step=activity', 2), false);
});

test('[TEST] 4번(가·나·다): FacesV2는 지울 수 없는 글·대기열 발송 완료·발송+알림장 겸용·알림장 전용 문구를 사실대로 짧게 안내해요', async () => {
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
      // published + sent_in_note 동시
      {
        id: 'p-both', status: 'published', sent_in_note: true, file_url: '/fb',
        faces: [{ id: 'fb1', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [] }],
      },
      // ready + sent_in_note (알림장 대표 전용)
      {
        id: 'p-note-only', status: 'ready', sent_in_note: true, file_url: '/fn',
        faces: [{ id: 'fn1', box: [10, 10, 90, 90], decision: 'auto', child_id: 'c1', decided_by: null, candidates: [] }],
      },
    ],
    review: [],
  };

  // 4(다) published + sent_in_note 저장 전: 가정(반 사진)과 보낸 알림장 둘 다 알림
  const bothHtml = render('/teacher/photos/faces?photo=p-both&face=fb1');
  assert.match(bothHtml, /가정과 알림장/);
  assert.match(bothHtml, /보낸 알림장 대표 사진/);
  assert.match(bothHtml, /자동으로 바뀌지 않아요/);

  // 4(다) ready + sent_in_note 저장 전: 소식·휴대폰 저장 사진 미변경 주의 포함
  const noteOnlyHtml = render('/teacher/photos/faces?photo=p-note-only&face=fn1');
  assert.match(noteOnlyHtml, /보낸 알림장 대표 사진/);
  assert.match(noteOnlyHtml, /자동으로 바뀌지 않아요/);

  // 4(나) 대기열 모드에서 cur/photo가 비어 photoPublished=false로 들어와도 sent_audience_count != null이면 발송 완료 안내 유지
  const queuePublishedDone = completionSummary({
    photoPublished: false,
    photoSentInNote: false,
    result: {
      photo_id: 'p-sent', face_id: 'f1', child_id: 'c2',
      sent_audience_count: 1, has_unsettled_faces: false, sent_in_note: false,
      remaining_copies: { org_posts: [], class_post_count: 0, growth_video_count: 0 },
    },
  });
  assert.match(queuePublishedDone.sub, /반 사진 앨범/);
  assert.match(queuePublishedDone.sub, /자동으로 바뀌지 않아요/);

  // 4(다) published + sent_in_note + 0명: "~에서 ~에서" 비문 없음
  const bothZero = completionSummary({
    photoPublished: true,
    photoSentInNote: true,
    result: {
      photo_id: 'p-both', face_id: 'fb1', child_id: null,
      sent_audience_count: 0, has_unsettled_faces: false, sent_in_note: true,
      remaining_copies: { org_posts: [], class_post_count: 0, growth_video_count: 0 },
    },
  });
  assert.doesNotMatch(bothZero.sub, /에서\s+보낸\s+가정에서/);
  assert.match(bothZero.sub, /보낸 가정에서 보이지 않게 내려갔어요/);

  // 4(다) ready + sent_in_note 완료: "에도" 대신 "에" + 휴대폰·소식 미변경 주의 포함
  const noteOnlyDone = completionSummary({
    photoPublished: false,
    photoSentInNote: true,
    result: {
      photo_id: 'p-note-only', face_id: 'fn1', child_id: 'c2',
      sent_audience_count: null, has_unsettled_faces: false, sent_in_note: true,
      remaining_copies: { org_posts: [], class_post_count: 0, growth_video_count: 0 },
    },
  });
  assert.doesNotMatch(noteOnlyDone.sub, /대표 사진에도/);
  assert.match(noteOnlyDone.sub, /보낸 알림장 대표 사진에/);
  assert.match(noteOnlyDone.sub, /자동으로 바뀌지 않아요/);

  // 4(가) can_delete 분류 확인
  const splitCopies = completionSummary({
    photoPublished: true,
    result: {
      photo_id: 'p-both', face_id: 'fb1', child_id: 'c2',
      sent_audience_count: 1, has_unsettled_faces: false, sent_in_note: false,
      remaining_copies: {
        org_posts: [
          { post_id: 'mine-1', lane: 'org', created_at: '2026-12-30T01:00:00Z', can_delete: true },
          { post_id: 'other-1', lane: 'org', created_at: '2026-12-30T02:00:00Z', can_delete: false },
        ],
        class_post_count: 0,
        growth_video_count: 0,
      },
    },
  });
  assert.deepEqual(splitCopies.deletableOrgPosts.map((p) => p.post_id), ['mine-1']);
  assert.deepEqual(splitCopies.otherOrgPosts.map((p) => p.post_id), ['other-1']);

  delete globalThis.faceDay;
});

test('[TEST] 4번(라): FeedV2는 삭제 후 오류(404)가 난 50개 밖 옛 포커스 글을 화면에 남기지 않고, 타인 글은 지울 수 없음을 사실대로 안내해요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import FeedV2 from '@/v2/live/FeedV2';
    export function render(path) {
      return renderToStaticMarkup(<MemoryRouter initialEntries={[path]}><FeedV2 /></MemoryRouter>);
    }
  `, {
    '@/domain/datetime': `export const fmtDate = (s) => s;`,
    '@/v2/live/useSheetDrag': `export const useSheetDrag = () => ({ grab: null, close: async () => {} });`,
    '@/v2/live/OnState': `export const OnState = ({ title }) => <div>{title}</div>; export const LoadFail = OnState; export const Fail = OnState;`,
    '@tanstack/react-query': `
      export const useMutation = () => ({ mutate: () => {} });
      export const useQueryClient = () => ({ invalidateQueries: () => {}, removeQueries: () => {} });
      export const useQuery = () => globalThis.focusedQuery;
    `,
    '@/api/client': `export class ApiError extends Error { constructor(s) { super(); this.status = s; } } export const api = async () => ({});`,
    '@/features/feed/Comments': `export const Comments = () => null; export const NO_DRAFT = { text: '' };`,
    '@/api/feed': `
      export const useDeletePost = () => ({ mutate: () => {}, isError: false });
      export const usePhotoUrl = () => ({ data: '' });
      export const usePosts = () => ({ data: globalThis.feedPosts, isLoading: false, isError: false, refetch: async () => {} });
    `,
    '@/app/session': `export const useSession = () => ({ user: { id: 'teacher-1', org_id: 'org-1', display_name: '김선생님' } });`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = false;`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
    '@/v2/live/Icons': `export const Back = () => null;`,
    '@/components/Toast': `export const useToast = () => () => {};`,
    '@/v2/live/media': `export const useClassId = () => 'cls-1';`,
    '@/v2/live/OrgCompose': `export default () => null;`,
    '@/v2/live/PhotoViewer': `export default () => null;`,
  });

  const staleDeleted = {
    id: 'old-post-1', author_id: 'teacher-1', body: '[TEST] 이미 지운 옛 글',
    created_at: '2026-12-01T01:00:00Z', photos: [], like_count: 0, liked_by_me: false, comment_count: 0,
  };
  const directorPost = {
    id: 'dir-post-1', author_id: 'director-1', body: '[TEST] 원장님이 올린 글',
    created_at: '2026-12-30T01:00:00Z', photos: [], like_count: 0, liked_by_me: false, comment_count: 0,
  };

  // 삭제 직후 404 오류가 나며 이전 캐시 data가 남아 있어도 화면에 그리면 안 된다
  globalThis.feedPosts = [directorPost];
  globalThis.focusedQuery = { data: staleDeleted, isError: true };
  const afterDeleteHtml = render('/teacher/feed?focus=old-post-1');
  assert.doesNotMatch(afterDeleteHtml, /이미 지운 옛 글/);

  // 타인이 올린 글에 focus로 들어왔을 때는 삭제 버튼이 없고 직접 지울 수 없음을 사실대로 알린다
  globalThis.focusedQuery = { data: undefined, isError: false };
  const otherHtml = render('/teacher/feed?focus=dir-post-1');
  assert.match(otherHtml, /원장님이 올린 글/);
  assert.match(otherHtml, /직접 지울 수/);
  assert.doesNotMatch(otherHtml, /글 삭제/);

  delete globalThis.feedPosts;
  delete globalThis.focusedQuery;
});

test('[TEST] 실제 Router PUSH·REPLACE·직접 진입 뒤 돌아가기는 아이 주소를 건너뛰지 않아요', async () => {
  const { createMemoryRouter } = await import('react-router');
  const { canPopToBack } = await fixture(`export { canPopToBack } from '@/v2/live/FacesV2';`, {
    '@/api/consents': `export const useClassroomConsents = () => ({});`,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({});`,
    '@/api/feed': `export const usePhotoUrl = () => ({});`,
    '@tanstack/react-query': `export const useQueryClient = () => ({}); export const useQuery = () => ({});`,
    '@/v2/live/PhotoViewer': `export default () => null;`,
    '@/v2/live/OnState': `export const OnState = () => null; export const LoadFail = () => null; export const Fail = () => null;`,
    '@/v2/live/media': `export const AiLine = () => null; export const Face = () => null; export const KidGrid = () => null; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'cls1'; export const useKids = () => ({});`,
  });
  const target = '/teacher/child?id=c1';
  for (const entry of ['push', 'replace', 'direct', 'legacy-replace']) {
    const router = createMemoryRouter([{ path: '*', element: null }], {
      initialEntries: entry === 'direct' ? ['/teacher/photos/faces?return=child:c1'] : ['/teacher/home', target],
      initialIndex: entry === 'direct' ? 0 : 1,
    });
    try {
      if (entry !== 'direct') await router.navigate('/teacher/photos/faces?return=child:c1', {
        replace: entry !== 'push',
        state: { from: target, ...(entry === 'legacy-replace' ? {} : { photoFaceEntry: entry }) },
      });
      const index = entry === 'push' ? 2 : entry === 'direct' ? 0 : 1;
      if (canPopToBack(router.state.location.state, target, index)) await router.navigate(-1);
      else await router.navigate(target, { replace: true });
      assert.equal(router.state.location.pathname + router.state.location.search, target, entry);
    } finally { router.dispose(); }
  }
});


test('[TEST] 묻기에서 찾은 사진도 null metadata는 반으로, 빈 child_ids는 미수신으로 구분해요', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import { Found } from '@/v2/parent/BuddyFound';
    export function render() { return renderToStaticMarkup(<MemoryRouter><Found look={{what:'photos',from:'2026-12-30',to:'2026-12-30'}} child={{id:'sib1',classroom_id:'star'}} name="하늘" onAsk={() => {}} /></MemoryRouter>); }
  `, {
    '@/api/client': 'export const api = async () => ({});',
    '@tanstack/react-query': 'export const useQuery = () => ({}); export const useQueries = () => [];',
    '@/api/feed': 'export const useAlbum = () => ({data: []});',
    '@/api/classPhotos': 'export const useFamilyClassPhotos = () => ({data: globalThis.foundPhotos}); export const onePerFile = x => x;',
    '@/api/meals': 'export const allergyLine = () => ""; export const NO_MARK = ""; export const noMark = () => false; export const useMeals = () => ({});',
    '@/api/requests': 'export const useMyRequests = () => ({});',
    '@/api/staff': 'export const kstDate = () => "2026-12-30"; export const calendarQuery = () => ({}); export const useCalendar = () => ({}); export const kstDay = x => x; export const kstHm = x => x;',
    '@/components/AuthPhoto': 'export const AuthPhoto = ({photo}) => <img src={photo.file_url} alt="" />;',
    '@/domain/notes': 'export const itemLabel = x => x; export const noMd = x => x;',
    '@/v2/parent/data': 'export const md = x => x; export const notesOn = () => ({}); export const useBus = () => ({});',
    '@/v2/parent/Todo': 'export const ConsultLine = () => null; export const ReqLine = () => null;',
  });
  const p = (id, child_ids) => ({id,child_ids,classroom_id:'star',taken_on:'2026-12-30',file_url:`/photo/${id}`});
  globalThis.foundPhotos = [p('own',['sib1']),p('other',['sib2']),p('null',null),p('empty',[])];
  try {
    const html = render();
    assert.match(html,/\/photo\/own/);
    assert.match(html,/\/photo\/null/);
    assert.doesNotMatch(html,/\/photo\/(other|empty)/);
  } finally { delete globalThis.foundPhotos; }
});
