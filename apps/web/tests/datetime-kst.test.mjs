import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { parseKST, formatKST, dayKST, hourKST, isoKST, fmtDate, fmtDateTime } = await fixture(`export * from '@/domain/datetime';`);
const time = { hour: '2-digit', minute: '2-digit', hour12: false };
for (const [iso, date, hm] of [['2026-12-29T14:59:00Z', '2026-12-29', '23:59'], ['2026-12-29T15:01:00Z', '2026-12-30', '00:01'], ['2026-12-31T15:00:00Z', '2027-01-01', '00:00']]) {
  test(`[TEST] 한국 자정과 연말 ${iso}`, () => {
    assert.equal(dayKST(iso), date); assert.equal(formatKST(iso, time), hm);
    assert.equal(fmtDateTime(iso), `${Number(date.slice(5, 7))}월 ${Number(date.slice(8))}일 ${hm}`);
  });
}
test('[TEST] 날짜·오프셋 없는 시각은 한국 시각', () => {
  for (const iso of ['2026-12-29', '2026-12-29T10:00', '2026-12-29T10:00:30.123', '2026-12-29T10:00:00+09:00']) {
    assert.equal(dayKST(iso), '2026-12-29'); assert.equal(fmtDate(iso), '12월 29일');
  }
  assert.equal(parseKST('2026-12-29T10:00').toISOString(), '2026-12-29T01:00:00.000Z');
  assert.equal(parseKST('2026-12-29').toISOString(), '2026-12-28T15:00:00.000Z');
  assert.equal(hourKST('2026-12-29T02:59:00Z') < 12, true); assert.equal(hourKST('2026-12-29T03:00:00Z') < 12, false);
});
test('[TEST] 한국 기기의 기존 글자·공백·오전/오후 보존', () => {
  const tz = process.env.TZ; process.env.TZ = 'Asia/Seoul';
  try { for (const iso of ['2026-12-29T14:59:00Z', '2026-12-29T15:01:00Z']) {
    const d = new Date(iso);
    for (const opts of [time, { hour: '2-digit', minute: '2-digit' }, { month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit' }, { month: 'long', day: 'numeric', weekday: 'short' }, { year: 'numeric', month: 'long', day: 'numeric' }, {}])
      assert.equal(formatKST(iso, opts), new Intl.DateTimeFormat('ko-KR', opts).format(d));
    assert.equal(fmtDateTime(iso), `${d.getMonth()+1}월 ${d.getDate()}일 ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`);
  } } finally { if (tz === undefined) delete process.env.TZ; else process.env.TZ = tz; }
});
const { ConsultDelay } = await fixture(`export { ConsultDelay } from '@/features/inbox/ConsultDelay';`, {
  react: `export const useState = v => { const s = globalThis.__kst; const i = s.i++; return [i in s.states ? s.states[i] : s.states[i] = v, x => s.states[i] = x]; };`,
  '@/api/client': `export class ApiError extends Error {}`,
  '@/api/requests': `export const useRequest = () => ({data:{consultation:{booking:{id:'[TEST]',period:{start:'2026-12-29T00:00:00Z',end:'2026-12-29T01:10:00Z'},room:'[TEST]'}}}}); export const useConsultDelay = () => ({mutate:(p,o)=>{globalThis.__kst.sent=p;o.onSuccess({booking:{expected_end_at:p.expectedEndAt}})}});`,
  '@/components/Button': `export const Button = () => null;`, '@/components/Sheet': `export const Sheet = () => null;`, '@/components/Toast': `export const useToast = () => () => {};`,
});
const nodes = x => x == null ? [] : Array.isArray(x) ? x.flatMap(nodes) : typeof x === 'object' ? [x, ...nodes(x.props?.children)] : [x];
test('[TEST] 상담 화면에서 보낸 예상 종료를 다시 읽어 같은 한국 시각 표시', t => {
  t.mock.timers.enable({ apis: ['Date'], now: new Date('2026-12-29T01:00:00Z') });
  globalThis.__kst = { i: 0, states: [true, 10, null] };
  try {
    const tree = ConsultDelay({ requestId: '[TEST]' });
    nodes(tree).find(x => x?.props?.children === '기록하기').props.onClick();
    const sent = globalThis.__kst.sent.expectedEndAt;
    assert.equal(sent, '2026-12-29T10:20:00+09:00'); assert.equal(isoKST(parseKST(sent)), sent);
    globalThis.__kst.i = 0;
    assert.match(nodes(ConsultDelay({ requestId: '[TEST]' })).filter(x => typeof x === 'string').join(''), /예상 종료 10:20/);
  } finally { delete globalThis.__kst; }
});
const shared = await fixture(`export * from '@/domain/datetime'; export { hm, ymd } from '@/v2/live/when';`);
test('[TEST] 공통 날짜 연산과 교직원 시각은 해외 TZ에서도 같은 KST 날짜', () => {
  const prior = process.env.TZ;
  try {
    for (const tz of ['UTC', 'Asia/Seoul', 'America/Los_Angeles']) {
      process.env.TZ = tz;
      assert.equal(shared.ymd('2026-12-29T23:50:00'), '2026-12-29');
      assert.equal(shared.hm('2026-12-29T23:50:00'), '23:50');
      assert.equal(shared.addDaysKST('2026-12-31', 1), '2027-01-01');
      assert.deepEqual(shared.weekRangeKST('2027-01-03T01:00:00Z'), {today:'2027-01-03',from:'2026-12-28',to:'2027-01-01'});
    }
  } finally { if (prior === undefined) delete process.env.TZ; else process.env.TZ = prior; }
});
