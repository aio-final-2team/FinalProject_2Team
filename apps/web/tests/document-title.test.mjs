import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 자료 공통 제목(12/29). 화면을 한 번 그린 뒤 칸을 채우거나 단추를 누르고 다시 그려요. */
const { upload, teamUpload, detail, titleFromFile } = await fixture(`
  import DocUploadSheet from '@/v2/live/DocUploadSheet';
  import { UploadSheet } from '@/features/teacher/UploadSheet';
  import DocumentV2 from '@/v2/live/DocumentV2';
  export { titleFromFile } from '@/domain/docTitle';
  export const upload = () => DocUploadSheet({ onClose() {}, onDone() {} });
  export const teamUpload = () => UploadSheet({ open: true, onClose() {} });
  export const detail = () => DocumentV2();
`, {
  /* 훅 상태를 밖에 두어 여러 번 그려도 이어지게 해요 */
  react: `
    export const useState = (v) => { const s = globalThis.slots, i = globalThis.at++; if (!(i in s)) s[i] = typeof v === 'function' ? v() : v; return [s[i], (n) => { s[i] = typeof n === 'function' ? n(s[i]) : n; }]; };
    export const useRef = () => ({ current: null }); export const useEffect = () => {};`,
  'react-dom': 'export const createPortal = (x) => x;',
  'react-router': `export const Link = 'a', useLocation = () => ({}), useNavigate = () => () => {}, useParams = () => ({ id: 'd1' }), useSearchParams = () => [new URLSearchParams()];`,
  '@/app/session': 'export const useSession = () => ({ role: globalThis.role });',
  '@/api/client': 'export class ApiError extends Error {}',
  '@/api/documents': `export const DOC_FILE_RE = /\\.(pdf|jpg)$/, DOC_FILE_TYPES = '.pdf', MAX_DOC_BYTES = 2e6, VISIBILITY_LABEL = { all: '모두' };
    export const DOC_IMAGE_RE = /\\.(jpg|jpeg|png|webp)$/i, DOC_FILE_HINT = 'PDF·한글·워드·글 파일이나 찍은 서류를 올릴 수 있어요';
    export const fitDocument = async (f) => globalThis.fit ? globalThis.fit(f) : f;
    export const DOC_TYPE_LABEL = { notice: '가정통신문', menu: '식단표', schedule: '일정', policy: '운영 규정' };
    export const useUploadDocument = () => ({ mutate: (v) => globalThis.sent.push(v), isPending: false });
    export const useDocument = () => ({ data: globalThis.doc });
    export const useRenameDocument = () => ({ mutate: (v, o) => { globalThis.sent.push(v); o.onSuccess(); }, reset() {}, error: globalThis.failed });
    export const useWithdrawDocument = () => ({ mutate() {}, isPending: false });`,
  '@/components/MenuReview': 'export const MenuReview = () => null;',
  '@/components/DocConflicts': 'export const DocConflicts = () => null;', '@/components/ReadingReview': 'export const ReadingReview = () => null;', '@/components/EventReview': 'export const EventReview = () => null;',
  '@/components/useSheetBack': 'export const useSheetBack = () => {};', '@/v2/live/useSheetDrag': 'export const useSheetDrag = () => ({ close() {} });',
  '@/components/Dock': `export const PrimaryButton = 'button', SubButton = 'button';`, '@/components/Sheet': `export const Sheet = 'section';`,
  '@/components/Toast': 'export const useToast = () => () => {};', '@/components/Markdown': `export const Markdown = 'p';`,
  '@/domain/notes': 'export const dateLabel = (d) => d;', '@/v2/live/AudienceCard': 'export default () => null;', '@/v2/live/Icons': 'export const Back = () => null;',
  '@/v2/live/InboxV2': 'export const Empty = () => null;', '@/v2/live/ThreadActions': `export const Sheet = 'section';`, '@/v2/live/OnState': `export const Fail = 'strong', LoadFail = 'strong';`,
});
globalThis.document = { querySelector: () => null, body: null };
const start = (more = {}) => Object.assign(globalThis, { slots: [], sent: [], failed: null, role: 'teacher', doc: undefined, fit: null }, more);
const nodes = (el, out = []) => {
  if (Array.isArray(el)) el.forEach((x) => nodes(x, out));
  else if (el && typeof el === 'object') {
    out.push(el);
    if (typeof el.type === 'function' && el.type.name === 'Rename') nodes(el.type(el.props), out);
    nodes(el.props?.children, out);
  }
  return out;
};
const text = (el) => (Array.isArray(el) ? el.map(text).join('') : el && typeof el === 'object' ? text(el.props?.children) : typeof el === 'string' || typeof el === 'number' ? String(el) : '');
const draw = (screen) => { globalThis.at = 0; const all = nodes(screen()); return { find: (f) => all.find(f), button: (t) => all.find((n) => n.type === 'button' && text(n) === t) }; };
const titleBox = (n) => n.type === 'input' && n.props.maxLength === 60;

for (const [name, screen] of [['선생님·원장 자료 화면', upload], ['원장 현황', teamUpload]]) for (const ext of ['pdf', 'jpg']) {
  test(`[TEST] ${name} ${ext}: 파일을 고르면 제목이 채워지고, 지우면 못 올리고, 고친 제목으로 올라가요`, async () => {
    start();
    assert.equal(draw(screen).find(titleBox), undefined);
    draw(screen).find((n) => n.props.type === 'file').props.onChange({ target: { files: [{ name: `재롱잔치 안내.v2.${ext}`, size: 10 }] } });
    await Promise.resolve();
    draw(screen).find((n) => n.props.type === 'date').props.onChange({ target: { value: '2026-12-28' } });
    assert.equal(draw(screen).find(titleBox).props.value, '재롱잔치 안내.v2');
    assert.equal(draw(screen).button('올리기').props.disabled, false);
    draw(screen).find(titleBox).props.onChange({ target: { value: '  ' } });
    assert.equal(draw(screen).button('올리기').props.disabled, true);
    draw(screen).find(titleBox).props.onChange({ target: { value: ' 재롱잔치 안내 ' } });
    draw(screen).button('올리기').props.onClick();
    assert.equal(sent[0].display_title, '재롱잔치 안내');
  });
}

test('[TEST] 긴 파일 이름은 60자까지, 맥에서 풀린 자모는 붙여서 채워요', () => {
  assert.equal(titleFromFile(`${'가'.repeat(80)}.pdf`.normalize('NFD')), '가'.repeat(60));
});

for (const [name, screen] of [['선생님·원장 자료 화면', upload], ['원장 현황', teamUpload]]) {
  test(`[TEST] ${name}: 먼저 고른 서류의 늦은 축소 결과가 나중 고른 파일을 덮지 않아요`, async () => {
    let finish;
    start({ fit: () => new Promise(resolve => { finish = resolve; }) });
    const input = draw(screen).find(n => n.props.type === 'file');
    input.props.onChange({ target: { files: [{ name: '먼저.jpg', size: 3e6 }] } });
    input.props.onChange({ target: { files: [{ name: '나중.pdf', size: 10 }] } });
    finish({ name: '먼저.jpg', size: 10 });
    await Promise.resolve(); await Promise.resolve();
    assert.equal(draw(screen).find(titleBox).props.value, '나중');
  });
}

const doc = { id: 'd1', title: 'a1.pdf', display_title: '재롱잔치 안내', doc_type: 'notice', status: 'active', ingest_status: 'succeeded', effective_from: '2026-12-28', effective_to: null, classroom_ids: ['star'], chunks: [] };
test('[TEST] 원문에서 제목을 고쳐 저장해요. 빈 제목은 저장하지 못해요', () => {
  start({ doc });
  assert.equal(text(draw(detail).find((n) => n.type === 'h1')), '재롱잔치 안내');
  assert.equal(text(draw(detail).find((n) => n.props.className === 'sub num')), '가정통신문 · 12/28');
  draw(detail).button('제목 고치기').props.onClick();
  draw(detail).find(titleBox).props.onChange({ target: { value: ' ' } });
  assert.equal(draw(detail).button('저장').props.disabled, true);
  draw(detail).find(titleBox).props.onChange({ target: { value: '재롱잔치 날짜 안내 ' } });
  draw(detail).find((n) => n.type === 'form').props.onSubmit({ preventDefault() {} });
  assert.deepEqual(sent, ['재롱잔치 날짜 안내']);
  assert.ok(draw(detail).button('제목 고치기'));
});

test('[TEST] 제목이 없던 예전 자료는 파일 이름에서 확장자를 빼고 고치기 시작해요', () => {
  start({ doc: { ...doc, title: '1. 겨울방학 안내.pdf', display_title: null } });
  draw(detail).button('제목 고치기').props.onClick();
  assert.equal(draw(detail).find(titleBox).props.value, '1. 겨울방학 안내');
  assert.equal(titleFromFile('1. 겨울방학 안내'), '1. 겨울방학 안내');
});

test('[TEST] 저장하지 못하면 까닭을 보여 줘요', () => {
  start({ doc, failed: new Error('x') });
  draw(detail).button('제목 고치기').props.onClick();
  assert.match(text(draw(detail).find((n) => n.type === 'strong')), /제목을 저장하지 못했어요/);
});

test('[TEST] 원 전체 자료의 제목은 원장님만 고쳐요', () => {
  start({ doc: { ...doc, classroom_ids: [] } });
  assert.equal(draw(detail).button('제목 고치기'), undefined);
  start({ doc: { ...doc, classroom_ids: [] }, role: 'director' });
  assert.ok(draw(detail).button('제목 고치기'));
});
