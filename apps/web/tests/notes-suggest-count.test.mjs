import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 활동 제안 사진 장수 계산은 제외·미사용 사진을 빼고 실제로 쓴 장수만 세어요', async () => {
  const { suggestedPhotoCounts } = await fixture(`export { suggestedPhotoCounts } from '@/v2/live/NotesFlowV2';`, {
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

  const nine = ['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'p8', 'p9'];
  // 9장 중 2장 동의·확인 제외, 나머지 7장 모두 후보 4개에 사용(QA #061 그대로)
  assert.deepEqual(
    suggestedPhotoCounts(
      nine,
      [{ photo_ids: ['p1'] }, { photo_ids: ['p2'] }, { photo_ids: ['p3', 'p4', 'p5'] }, { photo_ids: ['p6', 'p7'] }],
      [{ photo_id: 'p8' }, { photo_id: 'p9' }],
    ),
    { used: 7, left: 0, skippedCount: 2 },
  );

  // 9장 중 2장 동의 제외 + 2장 맞는 활동 없음 → 실제 사용 5장
  assert.deepEqual(
    suggestedPhotoCounts(
      nine,
      [{ photo_ids: ['p1', 'p2'] }, { photo_ids: ['p3', 'p4', 'p5'] }],
      [{ photo_id: 'p8' }, { photo_id: 'p9' }],
    ),
    { used: 5, left: 2, skippedCount: 2 },
  );

  // 9장 중 제외 없음, 2장 맞는 활동 없음, 중복 포함 시 유일 장수만 집계
  assert.deepEqual(
    suggestedPhotoCounts(
      nine,
      [{ photo_ids: ['p1', 'p2', 'p3'] }, { photo_ids: ['p3', 'p4', 'p5', 'p6', 'p7'] }],
      [],
    ),
    { used: 7, left: 2, skippedCount: 0 },
  );
});

test('[TEST] NotesFlowV2 활동 고르기 화면은 뺀 사진을 제외하고 실제로 쓴 사진 장수를 보여 줘요', async () => {
  const kept = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => kept.get(k) ?? null,
    setItem: (k, v) => kept.set(k, v),
    removeItem: (k) => kept.delete(k),
  };
  const nine = ['p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'p8', 'p9'];
  const acts = [
    { title: '블록', text: '[TEST] 블록 놀이', photo_ids: ['p1'], cover_photo_id: 'p1', sources: ['photo'], confirmed: false },
    { title: '독서', text: '[TEST] 그림책 보기', photo_ids: ['p2'], cover_photo_id: 'p2', sources: ['photo'], confirmed: false },
    { title: '미술', text: '[TEST] 색칠하기', photo_ids: ['p3', 'p4', 'p5'], cover_photo_id: 'p3', sources: ['photo'], confirmed: false },
    { title: '산책', text: '[TEST] 바깥 놀이', photo_ids: ['p6', 'p7'], cover_photo_id: 'p6', sources: ['photo'], confirmed: false },
  ];
  const skipped = [
    { photo_id: 'p8', reason: '교사가 사진 속 모든 얼굴을 확인하고 보호자 동의가 있는 사진을 골라 주세요.' },
    { photo_id: 'p9', reason: '교사가 사진 속 모든 얼굴을 확인하고 보호자 동의가 있는 사진을 골라 주세요.' },
  ];
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { MemoryRouter } from 'react-router';
    import NotesFlowV2 from '@/v2/live/NotesFlowV2';
    export function render(path) {
      return renderToStaticMarkup(<MemoryRouter initialEntries={[path]}><NotesFlowV2 /></MemoryRouter>);
    }
  `, {
    '@/components/Toast': `export const useToast = () => () => {};`,
    '@/domain/agentNames': `export const AGENT = { photo: '포토 에이전트', note: '알림장 에이전트' };`,
    '@/v2/live/OnState': `export const OnState = () => null; export const LoadFail = () => null; export const Fail = ({ children }) => <p>{children}</p>;`,
    '@/v2/live/RecordSheet': `export default () => null;`,
    '@/v2/live/HomeParts': `export const AddButton = () => null;`,
    '@tanstack/react-query': `
      export const useMutation = () => ({ data: globalThis.suggestResp, isPending: false, isError: false, isSuccess: !!globalThis.suggestResp, mutate: () => {} });
      export const useQuery = ({ queryKey }) => {
        if (queryKey[0] === 'notes') return { data: [], isLoading: false, isError: false };
        if (queryKey[0] === 'v2-day-photos') return { data: globalThis.dayPhotos, isPending: false, isLoading: false, isError: false };
        return { data: [], isLoading: false, isError: false };
      };
      export const useQueryClient = () => ({ invalidateQueries: async () => {} });
    `,
    '@/api/client': `export class ApiError extends Error {} export const api = async () => ({});`,
    '@/api/notes': `export const clearInputId = () => {}; export const fetchNotes = async () => []; export const loadInputId = () => null; export const notesQueryOptions = () => ({ queryKey: ['notes'] }); export const replaceNote = (n) => n; export const saveInputId = () => {};`,
    '@/api/care': `export const careDay = () => ''; export const useCareRequests = () => ({ data: [], isLoading: false, isError: false });`,
    '@/api/feed': `export const usePhotoUrl = () => ({ data: '' });`,
    '@/app/session': `export const useSession = () => ({ user: { classrooms: [{ name: '별빛반' }] } });`,
    '@/v2/live/Icons': `export const Back = () => null;`,
    '@/v2/live/media': `export const AiLine = ({ children }) => <p>{children}</p>; export const EditField = () => null; export const lenOf = (s) => s.length; export const thisWeek = () => ({ today: '2026-12-30' }); export const useClassId = () => 'cls1'; export const useKids = () => ({ data: [] });`,
    '@/v2/live/SentNotesV2': `export const CommonNote = () => null; export const noteDifferences = () => ({}); export const NotePreview = () => null; export const sharedNote = () => null; export const hasPersonalDiff = () => false;`,
    '@/v2/live/ThreadActions': `export const Sheet = () => null;`,
  });

  globalThis.dayPhotos = { items: nine.map((id) => ({ id, status: 'ready', file_url: `/${id}`, faces: [] })), blurry: [], review: [] };
  globalThis.suggestResp = { activities: acts, skipped_photos: skipped };
  kept.set('yuchion.v2.notePick.cls1.2026-12-30', JSON.stringify({ acts, picked: [0], photos: nine, skipped }));

  const html = render('/teacher/notes?step=activity');
  assert.match(html, /사진 2장은 동의·교사 확인이 필요해서 빼고 찾았어요/);
  assert.match(html, /사진 7장으로 활동 후보 4개를 만들었어요/);
  assert.doesNotMatch(html, /사진 9장으로 활동 후보 4개를 만들었어요/);
  assert.doesNotMatch(html, /맞는 활동이 없는 사진/);

  // 자료 단계에 다녀와 suggest.data가 비어도 저장된 skipped와 실제 사용 장수(7장)가 유지돼요
  globalThis.suggestResp = undefined;
  const restoredHtml = render('/teacher/notes?step=activity');
  assert.match(restoredHtml, /사진 2장은 동의·교사 확인이 필요해서 빼고 찾았어요/);
  assert.match(restoredHtml, /사진 7장으로 활동 후보 4개를 만들었어요/);
  assert.doesNotMatch(restoredHtml, /맞는 활동이 없는 사진/);

  // 사진 metadata가 없던 옛 저장값도 선택한 활동과 직접 고친 문장을 보존해요.
  const editedActs = acts.map((a, i) => i === 2 ? { ...a, text: '[TEST] 고쳐 둔 활동 문장이에요.' } : a);
  kept.set('yuchion.v2.notePick.cls1.2026-12-30', JSON.stringify({ acts: editedActs, picked: [2], skipped }));
  globalThis.dayPhotos.review = [{ photo_id: 'p3' }];
  const selectedHtml = render('/teacher/notes?step=activity');
  assert.match(selectedHtml, /aria-label="미술"[^>]*checked=""/);
  assert.doesNotMatch(selectedHtml, /aria-label="블록"[^>]*checked=""/);
  assert.match(selectedHtml, /고쳐 둔 활동 문장이에요/);
  assert.match(selectedHtml, /얼굴 확인 뒤 대표로 써요/);
  assert.match(selectedHtml, /href="\/teacher\/photos\/faces\?return=notes"/);

  delete globalThis.dayPhotos;
  delete globalThis.suggestResp;
  delete globalThis.sessionStorage;
});
