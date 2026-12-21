/**
 * 12/18 성주: "목데이터로 보이도록 다해줘". 선생님 리뉴얼 화면을 서버 없이 시연할 때 쓰는 가짜 응답.
 * 켜는 법: 주소에 ?mock=1 을 한 번 붙이면 이 브라우저에서 켜지고, ?mock=0 으로 끈다(또는 VITE_MOCK=true).
 * 로그인·내 정보(/auth, /me)는 그대로 서버로 간다. 켜져 있는 동안 저장·삭제 같은 쓰기 요청은 서버로 보내지 않는다.
 * 반·아이·시간은 캔버스 v2(별빛반 20명, 12월 11일 금요일)와 맞춘다.
 */
const KEY = "yuchion:mock";
if (typeof window !== "undefined") {
  const q = new URLSearchParams(window.location.search).get("mock");
  if (q === "1") localStorage.setItem(KEY, "1");
  if (q === "0") localStorage.removeItem(KEY);
}
export const MOCK_ON = import.meta.env.VITE_MOCK === "true" || (typeof window !== "undefined" && localStorage.getItem(KEY) === "1");

/* 기존 화면들이 '오늘' 기준으로 읽어서 목데이터도 오늘 날짜(한국 시간)에 맞춘다 */
const DAY = new Date(Date.now() + 9 * 3600_000).toISOString().slice(0, 10);
const shift = (n: number) => new Date(new Date(`${DAY}T00:00:00Z`).getTime() + n * 86400_000).toISOString().slice(0, 10);
const MON = shift(-((new Date(`${DAY}T00:00:00Z`).getUTCDay() + 6) % 7));
const md = (d: string) => `${d.slice(5, 7)}/${d.slice(8)}`;
const at = (hm: string, d = DAY) => `${d}T${hm}:00+09:00`;
/* 별빛반 20명 = 팀 시드 그대로(data/fixtures/kg-demo-01/daily_notes/roster_c4.json: 하늘·노을 + C4-01~18). id도 시드 UUID */
import ROSTER from "../../../../data/fixtures/kg-demo-01/daily_notes/roster_c4.json";
const KIDS = [...ROSTER.seed_children, ...ROSTER.children].map((c) => ({ id: c.child_id, name: c.display_name }));
export const CLASS = "00000000-0000-4000-8000-000000000101"; /* 시드 CLASS_STAR 별빛반 */
const NAMES = KIDS.map((k) => k.name);
const C = (n: number) => KIDS[n - 1].id;
/* 아이 프로필 사진은 팀 서버와 같은 길(API 75 profile_photo.file_url). 파일은 팀 저장소 data/fixtures/kg-demo-01/profile_photos(가상 얼굴) */
const kid = (i: number) => ({ id: KIDS[i].id, display_name: NAMES[i], classroom_id: CLASS, profile_photo: { file_url: `/api/v1/children/${KIDS[i].id}/profile-photo` } });
const CHILDREN = NAMES.map((_, i) => kid(i));

const CARE = [
  { id: "care1", type: "medication", title: "감기 시럽 3ml · 점심 먹은 뒤", status: "assigned", status_label: "할 일", updated_at: at("07:48"), created_at: at("07:48"), next_action: "complete", version: 1, unregistered_pickup: false, missing_fields: [], intent: "ask", child_id: C(1), child_name: NAMES[0], medication_time: "12:00", pickup_time: null },
  { id: "care2", type: "pickup", title: "할머니가 데리러 가세요", status: "assigned", status_label: "할 일", updated_at: at("08:10"), created_at: at("08:10"), next_action: "complete", version: 1, unregistered_pickup: false, missing_fields: [], intent: "ask", child_id: C(2), child_name: NAMES[1], medication_time: null, pickup_time: "16:05" },
  { id: "care3", type: "medication", title: "기침약 5ml · 낮잠 전", status: "completed", status_label: "끝남", updated_at: at("13:02"), created_at: at("08:31"), next_action: null, version: 2, unregistered_pickup: false, missing_fields: [], intent: "ask", child_id: C(12), child_name: NAMES[11], medication_time: "13:00", pickup_time: null, result_line: "13:00에 기침약 5ml를 먹였어요." },
];

const MENU_ROWS = ["잡곡밥 · 미역국 · 닭갈비 | 고구마", "카레라이스 · 오이무침 | 요거트", "비빔밥 · 콩나물국 | 바나나", "볶음밥 · 맑은국 · 김 | 떡", "현미밥 · 된장국 · 멸치호두볶음 | 귤"];
const MENU = ["| 날짜 | 점심 | 간식 |", "|---|---|---|", ...MENU_ROWS.map((r, i) => `| ${shift(-((new Date(`${DAY}T00:00:00Z`).getUTCDay() + 6) % 7) + i).slice(5)}(${"월화수목금"[i]}) | ${r} |`)].join("\n");
const DOCS = [
  { id: "d0", title: `이번 주 식단표 (${md(MON)}~${md(shift(-((new Date(`${DAY}T00:00:00Z`).getUTCDay() + 6) % 7) + 4))})`, doc_type: "menu", status: "active", effective_from: MON, effective_to: null, ingest_status: "succeeded", chunk_count: 1, chunks: [{ index: 0, location: "1쪽", content: MENU, suspicious: false }] },
  { id: "d1", title: "12월 식단표", doc_type: "menu", status: "active", effective_from: "2026-12-01", effective_to: "2026-12-31", ingest_status: "succeeded", chunk_count: 18 },
  { id: "d2", title: "가정통신문 12월 2주", doc_type: "notice", status: "active", effective_from: "2026-12-07", effective_to: "2026-12-13", ingest_status: "succeeded", chunk_count: 6 },
  { id: "d3", title: "12월 원 일정", doc_type: "schedule", status: "active", effective_from: "2026-12-01", effective_to: "2026-12-31", ingest_status: "succeeded", chunk_count: 9 },
  { id: "d4", title: "운영 규정 2026", doc_type: "policy", status: "active", effective_from: "2026-03-01", effective_to: null, ingest_status: "succeeded", chunk_count: 41 },
];


const CONSENTS = NAMES.map((n, i) => ({ child_id: KIDS[i].id, display_name: n, guardians_total: 2, guardians_complete: i === 16 || i === 17 ? 1 : 2, complete: !(i === 16 || i === 17) }));

const MEMORIES = [
  { id: 1, kind: "tone", reason_code: null, content: "보호자께는 '~해 주세요'보다 '~해 주시면 좋겠어요'로 써요.", structured: {}, created_at: at("16:20", shift(-2)), source: "memory" },
  { id: 2, kind: "tone", reason_code: null, content: "아이 이름 뒤에는 '이가/가'를 붙여 불러요. (하늘이가)", structured: {}, created_at: at("16:31", shift(-3)), source: "memory" },
  { id: 3, kind: "rejection_reason", reason_code: "wrong_fact", content: "체육 수업 요일을 목요일로 적은 초안을 고쳤어요.", structured: {}, created_at: at("10:05", shift(-6)), source: "memory" },
  { id: 4, kind: "care_note", reason_code: null, content: "은우는 견과류 알레르기가 있어요.", structured: {}, created_at: at("09:12", shift(-10)), child_id: C(9), child_name: NAMES[8], source: "memory" },
];

const JOINS = [{ id: "j1", invite_id: "inv1", child_id: C(17), child_name: NAMES[16], classroom_id: CLASS, display_name: "채아 아빠", relation: "father", status: "pending", created_at: at("09:40") }];

const BUSY = [
  { id: 1, user_id: "me", start_at: at("10:00"), end_at: at("11:00"), kind: "class" },
  { id: 2, user_id: "me", start_at: at("14:00"), end_at: at("15:00"), kind: "meeting" },
  { id: 3, user_id: "me", start_at: at("09:00", shift(3)), end_at: at("10:00", shift(3)), kind: "duty" },
];

const NOTIFS = [
  { id: 3, kind: "request_urgent", title: "건우 · 무릎 다친 일 문의", body: "원장님께도 함께 전달됐어요.", request_id: "r-urgent", subject_type: "request", subject_id: null, read_at: null, deliver_after: at("11:42") },
  { id: 2, kind: "request_new", title: "하윤 · 내일 준비물 문의", body: "AI 초안이 준비됐어요.", request_id: "r-hayun", subject_type: "request", subject_id: null, read_at: null, deliver_after: at("10:12") },
  { id: 1, kind: "consult_new", title: "서준 · 상담 신청 (오늘 16:00)", body: "보호자가 시간을 골랐어요.", request_id: "r-seojun", subject_type: "request", subject_id: null, read_at: at("09:00"), deliver_after: at("08:50") },
];

/* 아래 탭 숫자: 받은함 확인 필요 3, 알림장 확인 1 (캔버스와 같게) */
const card = (id: string, request_type: string, title: string, child: string, extra: Record<string, unknown> = {}) => ({
  id, kind: "reply", status: "awaiting_review", status_label: "확인 필요", version: 1, request_id: `r-${id}`, request_type, title,
  urgency: null, risk_level: null, risk_category: null, is_urgent: false, repeat_count: null, check: { passed: true, issue_count: 0 },
  parent_choice_count: null, classroom: { id: CLASS, name: "별빛반" }, assignee: null, due_at: null, is_delayed: false, hold_until: null,
  child_id: NAMES.includes(child) ? C(NAMES.indexOf(child) + 1) : null, child_name: child, requester_name: `${child} 엄마`, ...extra,
});
const CARD_ITEMS: Record<string, unknown[]> = {
  needs_review: [
    card("k1", "inquiry", "무릎 다친 일 문의", "건우", { is_urgent: true, risk_level: "high" }),
    card("k2", "inquiry", "다음 주 준비물", "하윤"),
    card("k3", "consult", "상담 신청 · 오늘 16:00", "서준", { parent_choice_count: 1 }),
  ],
  in_progress: [card("k4", "inquiry", "낮잠 이불", "서준", { status: "in_progress", status_label: "진행 중" }), card("k5", "inquiry", "하원 시간 변경", "아린", { status: "in_progress", status_label: "진행 중" })],
  done: [card("k6", "inquiry", "체육복 문의", "시우", { status: "done", status_label: "끝남" }), card("k7", "inquiry", "우유 알레르기", "은우", { status: "done", status_label: "끝남" })],
};
const cards = (path: string) => {
  const q = new URL(path, "http://mock").searchParams;
  const filters = { ...CARD_ITEMS };
  if (nstate() === "sent") filters.needs_review = [
    ...filters.needs_review,
    card("k8", "inquiry", "알림장 답장", NAMES[2], { request_id: "r-t-2" }),
  ];
  const filter = q.get("filter");
  const kind = q.get("request_type");
  const page = Number(q.get("page") ?? 1);
  const size = Number(q.get("size") ?? 20);
  const rows = (filter ? filters[filter] ?? [] : Object.values(filters).flat()) as { request_type: string }[];
  const items = kind && kind !== "all" ? rows.filter((row) => row.request_type === kind) : rows;
  return { total: items.length, page, size, items: items.slice((page - 1) * size, page * size), counts: { unassigned: 0, needs_review: filters.needs_review.length, uncertain: 0, on_hold: 0, in_progress: 2, done: 2 }, type_counts: {} };
};
/* 보호자 답장(NoteReply: request_id·body·status·created_at). status는 팀 API 요청 상태값. 문의가 섞인 답장은 받은함 카드로도 간다 */
const REPLY_BODY = ["오늘 블록 놀이 사진 보니 정말 즐거워 보이네요. 감사합니다!", "약 챙겨 주셔서 감사해요. 저녁에도 한 번 더 먹일게요.", "내일 체육복 꼭 챙겨 보낼게요. 혹시 운동화도 필요할까요?", "요즘 집에서도 그림 그리기를 좋아해요. 늘 고맙습니다."];
/* 지난 알림장 아이별 줄(서버 key "child", label "아이 메모"). 일부 아이만 */
const PAST_STORY = ["가장 큰 잎을 찾아 친구에게 보여 주며 크기를 견주어 봤어요.", "낙엽을 밟을 때 나는 소리가 재미있다며 여러 번 걸어 봤어요.", "모은 잎을 색깔별로 나누어 줄을 세웠어요.", "작은 잎을 손바닥에 올려 두고 오래 들여다봤어요."];
const REPLY = (i: number, created_at: string, status: string, key = "t") => ({ request_id: `r-${key}-${i}`, body: REPLY_BODY[i % REPLY_BODY.length], status, created_at });
const NOTES = CHILDREN.map((c, i) => ({ id: `n${i + 1}`, child_id: c.id, note_date: DAY, status: i === 0 ? "needs_check" : "ready", content: { items: i === 0 ? [{ key: "day", label: "오늘 하루", value: "색깔 블록을 높이 쌓아 탑을 만들었어요. 큰 블록을 아래에 두는 방법을 친구들과 찾아봤어요.", source: { type: "teacher_input" } }, { key: "medication", label: "투약", value: "감기 시럽 3ml를 점심 먹은 뒤 먹일 예정이에요.", source: { type: "request" } }] : [] }, open_checks: i === 0 ? [{ id: "oc1", item_key: "request", kind: "care", problem: "\"먹일 예정이에요\"라고 적혀 있는데 12:04 투약 완료 기록이 있어요.", action: "\"먹였어요\"로 바꾸기", sentence: "감기 시럽 3ml를 점심 먹은 뒤 먹였어요.", request_id: null }] : [], confirmed_at: null, sent_at: null, replies: [] as unknown[], photos: [], version: 1 }));
/* 지난 날짜 알림장: API 그대로 status sent + sent_at, 보호자 답장(replies) 몇 개 */
/* 알림장 흐름 목데이터 상태(오늘): none(초안 전) → made(초안 있음, 확인 단계) → sent. 주소에 ?notes=new 를 붙이면 처음(자료)부터 */
const NKEY = "yuchion.mock.notes";
type NState = "none" | "made" | "sent";
const nstate = (): NState => {
  try {
    const u = new URL(location.href);
    if (u.searchParams.get("notes") === "new") {
      sessionStorage.setItem(NKEY, "none"); sessionStorage.removeItem(`${NKEY}.resolved`); sessionStorage.removeItem(`${NKEY}.day`); sessionStorage.removeItem(`${NKEY}.sup`); sessionStorage.removeItem(`${NKEY}.manual`); Object.keys(sessionStorage).filter((k) => k.startsWith(`${NKEY}.edit.`) || k.startsWith(`${NKEY}.version.`)).forEach((k) => sessionStorage.removeItem(k)); sessionStorage.removeItem(`yuchion.v2.noteSup.${DAY}`); sessionStorage.removeItem(`yuchion.v2.notePick.${DAY}`);
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith("yuchion.input.") && key.endsWith(`.${DAY}`) && localStorage.getItem(key) === "in-1") localStorage.removeItem(key);
      }
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith("yuchion.v2.pendingDraft.") && key.endsWith(`.${DAY}`) && sessionStorage.getItem(key) === "in-1") sessionStorage.removeItem(key);
      }
      u.searchParams.delete("notes"); history.replaceState(history.state, "", u.pathname + u.search + u.hash); // 한 번만 처음으로
    }
    return (sessionStorage.getItem(NKEY) as NState | null) ?? "made";
  } catch { return "made"; }
};
const setN = (v: NState) => { try { sessionStorage.setItem(NKEY, v); } catch { /* 목데이터 */ } };
const resolvedIds = (): string[] => { try { return JSON.parse(sessionStorage.getItem(`${NKEY}.resolved`) ?? "[]"); } catch { return []; } };
/* 준비물 줄(develop review.supplies_lines): 비우면 다음 등원일(12/22) 확정 가정통신문 원문, "없음"이면 줄 없음, 쓰면 선생님 글 */
const polishSup = (v: string) => {
  if (/[요다]\.?$/.test(v)) return v;
  const last = v.charCodeAt(v.length - 1);
  const josa = last >= 0xac00 && last <= 0xd7a3 && (last - 0xac00) % 28 ? "을" : "를";
  return `${v}${josa} 준비해 주세요.`;
};
const supLine = () => {
  const v = (() => { try { return sessionStorage.getItem(`${NKEY}.sup`) ?? ""; } catch { return ""; } })().trim();
  if (v === "없음") return [];
  /* 짧게 쓴 준비물을 보호자에게 보낼 문장으로 다듬은 모습(12/21 성주 결정). 현 서버는 쓴 그대로 넣는다 → 서버 연결 때 필요한 것 */
  if (v) return [{ key: "supplies", label: "준비물", value: polishSup(v), source: { type: "teacher_input" as const } }];
  /* 12/21 A안(서버 변경 요청 중): 비우면 다음 등원일 통신문에서 '준비물만' 뽑는다. 12/22 문단은 생일잔치 공지이고 "준비물 없이"라 줄을 넣지 않는다. 공지는 공지사항에만 */
  return [];
};
const stored = (key: string) => {
  try { return sessionStorage.getItem(`${NKEY}.${key}`); } catch { return null; }
};
const mealLine = (date: string) => {
  const day = new Date(`${date}T00:00:00Z`).getUTCDay();
  const [lunch, snack] = (MENU_ROWS[day - 1] ?? "").split(" | ");
  return lunch ? [{ key: "meal", label: "식사", value: `점심: ${lunch}
간식: ${snack}`, source: { type: "teacher_input" } }] : [];
};
type MockLine = { key: string; label: string; value: string; source: { type: string } };
const editedLines = (id: string) => {
  try {
    const value = JSON.parse(stored(`edit.${id}`) ?? "null") as MockLine[] | null;
    return value?.every((line) => line.label && line.source) ? value : null;
  } catch { return null; }
};
const todayNotes = () => {
  const st = nstate();
  if (st === "none") return [];
  const done = resolvedIds();
  const day = NOTES[0].content.items.find((line) => line.key === "day");
  const dayText = stored("day");
  const manual = stored("manual") === "1";
  const photos = manual ? [] : [{ photo_id: "cp-001", file_url: "/api/v1/class-photos/cp-001/file", caption: "블록으로 탑 쌓기" }];
  return NOTES.map((n, i) => {
    const ok = done.includes(n.id) || n.status !== "needs_check";
    const common = day ? [{ ...day, value: dayText || day.value }] : [];
    const own = n.content.items.filter((line) => line.key !== "day" && line.key !== "supplies");
    const base = {
      ...n, input_id: "in-1", photos,
      content: { items: editedLines(n.id) ?? [...common, ...own, ...mealLine(DAY), ...supLine()] },
      status: ok ? "ready" : n.status, open_checks: ok ? [] : n.open_checks,
      version: 1 + Number(stored(`version.${n.id}`) ?? 0),
    };
    return st === "sent" ? { ...base, status: "sent", confirmed_at: at("16:40"), sent_at: at("16:47"), replies: i % 7 === 2 ? [REPLY(i, at(i === 2 ? "17:10" : "17:32"), i === 2 ? "awaiting_review" : "completed")] : [] } : base;
  });
};
/* 자료 단계: 오늘 관찰 기록(API: GET /classrooms/{id}/records → DailyRecordsOut). 17명에게 남김, 3명은 기록 없음 */
const REC_KEY = "yuchion.mock.records";
const newRecs = (): unknown[] => { try { return JSON.parse(sessionStorage.getItem(REC_KEY) ?? "[]"); } catch { return []; } };
const RECORDS = () => [...newRecs(), ...RECORDS0()];
const RECORDS0 = () => CHILDREN.slice(0, 17).flatMap((c, i) => (i % 2 ? [0] : [0, 1]).map((j) => ({ id: `rec-${i}-${j}`, child_id: c.id, classroom_id: CLASS, note_date: DAY, author_id: "t1", body: j ? "친구에게 낙엽을 나눠 줬어요." : "낙엽 크기를 비교하며 이야기했어요.", created_at: at(j ? "11:20" : "10:40") })));
/* 활동 후보(API: POST /classrooms/{id}/note-activities/suggest → ActivitySuggestions). 사진은 반 사진(cp-*) 그대로 */
const SUGGEST = { activities: [
  { title: "블록으로 탑 쌓기", text: "색깔 블록을 높이 쌓아 탑을 만들었어요. 무너지지 않게 큰 블록을 아래에 두는 방법을 친구들과 찾아봤어요.", photo_ids: ["cp-001", "cp-017"], cover_photo_id: "cp-001", sources: ["photo"], confirmed: false, check_note: null },
  { title: "텃밭에 물 주기", text: "바깥놀이 시간에 물뿌리개로 텃밭 꽃에 물을 주었어요. 흙이 젖어 색이 바뀌는 것을 살펴봤어요.", photo_ids: ["cp-009"], cover_photo_id: "cp-009", sources: ["photo"], confirmed: false, check_note: null },
  { title: "그림 그리기", text: "좋아하는 것을 떠올려 크레파스로 그림을 그리고 친구에게 소개했어요.", photo_ids: ["cp-013"], cover_photo_id: "cp-013", sources: ["photo"], confirmed: false, check_note: null },
  { title: "탬버린 연주", text: "노래에 맞춰 탬버린을 흔들며 박자를 느껴 봤어요.", photo_ids: ["cp-008", "cp-005"], cover_photo_id: "cp-008", sources: ["photo"], confirmed: false, check_note: null },
], unused_photo_ids: [] };
let draftPolls = 0;
const notesOn = (date: string) =>
  date === DAY ? todayNotes() : date > DAY ? [] : CHILDREN.map((child, i) => {
    const id = `n-${date}-${i}`;
    const items = [
      { key: "day", label: "오늘 하루", value: "바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요.", source: { type: "teacher_input" } },
      { key: "supplies", label: "준비물", value: "내일 체육복을 준비해 주세요.", source: { type: "document" } },
      ...mealLine(date),
      ...(i % 3 === 0 ? [{ key: "child", label: "아이 메모", value: PAST_STORY[i % PAST_STORY.length], source: { type: "teacher_input" } }] : []),
    ];
    return {
      id, child_id: child.id, note_date: date, status: "sent", content: { items: editedLines(id) ?? items },
      open_checks: [], confirmed_at: `${date}T07:40:00Z`, sent_at: `${date}T07:47:00Z`,
      version: 1 + Number(stored(`version.${id}`) ?? 0), photos: [],
      replies: i % 6 === 1 ? [REPLY(i, `${date}T10:20:00Z`, "completed", date)] : [],
    };
  });

type Route = [RegExp, (path: string) => unknown];
const GET: Route[] = [
  [/^\/api\/v1\/care-requests/, () => ({ items: CARE, total: CARE.length })],
  [/^\/api\/v1\/meal-photos/, (p: string) => mealPhotos(p)],
  [/^\/api\/v1\/documents\/menu-/, (p: string) => ({ document: MENU_DOCS.find((d) => p.includes(d.id)) })],
  [/^\/api\/v1\/documents\/doc-(SC|NT)-/, (p: string) => {
    const id = new URL(p, "http://x").pathname.split("/").pop();
    return { document: CALENDAR_DOCS.find((document) => document.id === id) };
  }],
  [/^\/api\/v1\/documents\/d\d/, (p: string) => ({ document: { chunks: [], ...DOCS.find((d) => p.split("?")[0].endsWith(`/${d.id}`)) } })],
  [/^\/api\/v1\/documents/, () => ({ items: [...MENU_DOCS, ...DOCS.slice(1)] })],
  [/^\/api\/v1\/calendar/, (p: string) => calendar(p)],
  [/^\/api\/v1\/classrooms\/[^/]+\/consents/, () => ({ items: CONSENTS })],
  [/^\/api\/v1\/classrooms\/[^/]+\/children/, () => ({ items: CHILDREN })],
  [/^\/api\/v1\/memories/, () => ({ items: MEMORIES, total: MEMORIES.length })],
  [/^\/api\/v1\/join-requests/, () => ({ items: JOINS })],
  [/^\/api\/v1\/invites/, () => ({ items: [] })],
  [/^\/api\/v1\/staff\/busy-blocks/, () => ({ items: BUSY })],
  [/^\/api\/v1\/me\/notification-settings/, () => ({ quiet_start: "21:00", quiet_end: "07:00" })],
  [/^\/api\/v1\/notifications/, () => ({ items: NOTIFS, total: NOTIFS.length })],
  [/^\/api\/v1\/cards\?/, cards],
  [/^\/api\/v1\/cards\/k\d/, (p: string) => cardDetail(p)],
  [/^\/api\/v1\/classrooms\/[^/]+\/class-photos/, () => photoDay()],
  [/^\/api\/v1\/classrooms\/[^/]+\/posts/, () => ({ items: FEED.map((f) => postView(f, myId())), total: FEED.length, page: 1, size: 50 })],
  [/^\/api\/v1\/posts\/[^/]+\/comments/, (p: string) => { const f = FEED.find((x) => x.id === p.split("/")[4]); const items = (f?.comments ?? []).map((c) => ({ ...c, post_id: f!.id })); return { items, total: items.length, page: 1, size: 50 }; }],
  [/^\/api\/v1\/daily-notes\?/, (p: string) => { const items = notesOn(new URL(p, "http://x").searchParams.get("date") ?? DAY); return { items, total: items.length, page: 1, size: 100 }; }],
];

const rv = (id: string, kind: string, reason: string, work: string, t: Partial<Record<"card_id" | "daily_note_id", string>> = {}, actions = ["confirm", "recheck"]) =>
  ({ id, version: 1, kind, reason, target: { work_type: work, source_kind: t.card_id ? "request" : work, source_id: id, card_id: t.card_id ?? null, daily_note_id: t.daily_note_id ?? null, consultation_note_id: null }, allowed_actions: actions });
const REVIEWS = [
  rv("rv1", "reply_draft", "H3", "inquiry", { card_id: "k2" }),
  rv("rv2", "needs_info", "H1", "event_check", {}, ["confirm", "recheck", "create_followup"]),
  rv("rv3", "needs_info", "H4", "photo"),
];

/** 목데이터 응답. 맡지 않는 주소면 undefined → 원래대로 서버에 묻는다 */
export function mockApi(path: string, init?: RequestInit): unknown {
  if (!MOCK_ON || path.startsWith("/api/v1/auth/") || path === "/api/v1/me") return undefined;
  const method = (init?.method ?? "GET").toUpperCase();
  if (method === "POST" && path.startsWith("/api/v1/staff/ask")) return ask(init);
  if (method === "POST" && /^\/api\/v1\/cards\/[^/]+\/(bookings|decisions)$/.test(path)) return { ok: true };
  /* 검토함(GET /staff/reviews, POST /staff/reviews/{id}/decisions): AI가 사람 확인을 넘긴 항목. 확인하면 목록에서 빠진다 */
  if (path.startsWith("/api/v1/staff/reviews")) {
    const m = path.match(/staff\/reviews\/([^/]+)\/decisions/);
    if (method === "POST" && m) { const i = REVIEWS.findIndex((r) => r.id === m[1]); const r = REVIEWS.splice(i, 1)[0]; return { id: m[1], version: (r?.version ?? 1) + 1, action: JSON.parse(String(init?.body ?? "{}")).action, followup_request_id: null }; }
    if (method === "GET") return { items: REVIEWS, total: REVIEWS.length, page: 1, size: 100 };
  }
  /* 반 사진 올리기(POST /classrooms/{id}/class-photos, files): 고른 파일을 이 탭 안에서만 보여 준다(새로고침하면 사라짐) */
  if (method === "POST" && /\/classrooms\/[^/]+\/class-photos(\?|$)/.test(path) && init?.body instanceof FormData) {
    for (const f of init.body.getAll("files")) if (f instanceof File) UPLOADED.push({ id: `up-${String(UPLOADED.length + 1).padStart(3, "0")}`, url: URL.createObjectURL(f), type: f.type, size: f.size });
    return { items: [] };
  }
  /* 자료 올리기(POST /documents, multipart): 목록 맨 위에 더한다. 파일 이름에 '겨울방학'이 있으면 기존 '겨울방학 안내'(12/24)와 날짜가 달라 게시 보류(conflict_pending) */
  if (method === "POST" && /^\/api\/v1\/documents$/.test(path) && init?.body instanceof FormData) {
    const f = init.body.get("file"); const name = f instanceof File ? f.name.replace(/\.(md|markdown|txt)$/i, "") : "새 자료";
    const held = /겨울방학/.test(name);
    const doc = { id: `d${90 + DOCS.length}`, title: name, doc_type: String(init.body.get("doc_type") ?? "notice"), status: held ? "conflict_pending" : "active", effective_from: String(init.body.get("effective_from") ?? DAY), effective_to: null, ingest_status: "succeeded", chunk_count: 1,
      conflicts: held ? [{ kind: "date", label: "겨울방학 시작", value: "2026-12-26", other_value: "2026-12-24", other_document_title: "겨울방학 안내" }] : [] };
    DOCS.splice(1, 0, doc as (typeof DOCS)[number]);
    return { document: doc };
  }
  /* 가정에 보내기(POST /classrooms/{id}/class-photos/publish {photo_ids}) · 얼굴 지정(PATCH /class-photos/{p}/faces/{f}) · 반 피드 글(POST /classrooms/{id}/posts) */
  if (method === "POST" && /\/class-photos\/publish/.test(path)) { const ids = (JSON.parse(String(init?.body ?? "{}")).photo_ids ?? []) as string[]; ids.forEach((i) => PUBLISHED.add(i)); return { photo_ids: ids }; }
  if (method === "PATCH" && /^\/api\/v1\/class-photos\/[^/]+\/faces\//.test(path)) { const pid = path.split("/")[4]; FACE_DONE[pid] = JSON.parse(String(init?.body ?? "{}")).child_id ?? null; return { ok: true }; }
  if (method === "POST" && /\/classrooms\/[^/]+\/posts$/.test(path) && init?.body instanceof FormData) {
    const id = `post-${Date.now()}`; const fs = init.body.getAll("files").filter((f): f is File => f instanceof File);
    fs.forEach((f, i) => { POSTED[`${id}-p${i}`] = URL.createObjectURL(f); });
    FEED.unshift({ id, author_id: ME, body: String(init.body.get("body") ?? ""), created_at: new Date().toISOString(), photos: fs.map((f, i) => ({ id: `${id}-p${i}`, post_id: id, media_type: f.type, size_bytes: f.size, created_at: new Date().toISOString(), file_url: `/api/v1/post-photos/${id}-p${i}/file` })), like_count: 0, liked_by_me: false, comments: [] });
    return { post: postView(FEED[0], myId()) };
  }
  const like = path.match(/^\/api\/v1\/posts\/([^/]+)\/like$/);
  if (like && (method === "PUT" || method === "DELETE")) { const f = FEED.find((x) => x.id === like[1]); if (f && f.liked_by_me !== (method === "PUT")) { f.liked_by_me = method === "PUT"; f.like_count += f.liked_by_me ? 1 : -1; } return {}; }
  const cm = path.match(/^\/api\/v1\/posts\/([^/]+)\/comments/);
  if (cm && method === "POST") { const c = { id: `c${Date.now()}`, body: JSON.parse(String(init?.body ?? "{}")).body, author_label: "나", created_at: new Date().toISOString(), can_delete: true }; FEED.find((x) => x.id === cm[1])?.comments.push(c); return { comment: { ...c, post_id: cm[1] } }; }
  const del = path.match(/^\/api\/v1\/posts\/([^/]+)$/);
  if (del && method === "DELETE") { const i = FEED.findIndex((x) => x.id === del[1]); if (i >= 0) FEED.splice(i, 1); return {}; }
  /* 관찰 기록 남기기(POST /classrooms/{id}/records, DailyRecordIn): 목록에 바로 더한다 */
  if (method === "POST" && /\/classrooms\/[^/]+\/records/.test(path)) {
    const b = JSON.parse(String(init?.body ?? "{}")) as { child_id: string; body: string; note_date?: string };
    const rec = { id: `rec-new-${Date.now()}`, child_id: b.child_id, classroom_id: CLASS, note_date: b.note_date ?? DAY, author_id: "t1", body: b.body, created_at: new Date().toISOString() };
    try { sessionStorage.setItem(REC_KEY, JSON.stringify([...newRecs(), rec])); } catch { /* 목데이터 */ }
    return rec;
  }
  if (method === "POST" && /\/note-activities\/suggest/.test(path)) return structuredClone(SUGGEST);
  if (method === "POST" && path === "/api/v1/daily-notes/drafts") {
    const body = JSON.parse(String(init?.body ?? "{}")) as { activities?: string | null; activity_items?: { text: string }[]; supplies?: string };
    try {
      sessionStorage.setItem(`${NKEY}.sup`, body.supplies ?? "");
      sessionStorage.setItem(`${NKEY}.day`, body.activities ?? (body.activity_items ?? []).map((item) => item.text).join("\n"));
      sessionStorage.setItem(`${NKEY}.manual`, body.activities ? "1" : "0");
    } catch { /* 목데이터 */ }
    setN("made");
    draftPolls = 0;
    return { input_id: "in-1", draft_status: "running", error: null };
  }
  if (method === "POST" && /^\/api\/v1\/daily-notes\/drafts\/[^/]+\/regenerate$/.test(path)) {
    setN("made");
    draftPolls = 0;
    return { input_id: path.split("/")[5], draft_status: "running", error: null, kept_edited: resolvedIds().length };
  }
  if (method === "GET" && path.startsWith("/api/v1/daily-notes/drafts/")) return { input_id: "in-1", draft_status: ++draftPolls >= 3 ? "succeeded" : "running", error: null };
  if (method === "POST" && path === "/api/v1/daily-notes/send") { setN("sent"); return { sent_count: CHILDREN.length }; }
  const noteMutation = path.match(/^\/api\/v1\/daily-notes\/(n[\d-]+)(\/correct)?$/);
  if (noteMutation && (method === "PATCH" || (method === "POST" && noteMutation[2]))) {
    const [, id] = noteMutation;
    const date = id.startsWith("n-") ? id.slice(2, 12) : DAY;
    const body = JSON.parse(String(init?.body ?? "{}")) as { content?: { items: MockLine[] }; confirm?: boolean };
    try {
      if (body.confirm) sessionStorage.setItem(`${NKEY}.resolved`, JSON.stringify([...new Set([...resolvedIds(), id])]));
      if (body.content) {
        sessionStorage.setItem(`${NKEY}.edit.${id}`, JSON.stringify(body.content.items));
        sessionStorage.setItem(`${NKEY}.version.${id}`, String(Number(stored(`version.${id}`) ?? 0) + 1));
      }
    } catch { /* 목데이터 */ }
    return { note: notesOn(date).find((note) => note.id === id) };
  }
  if (method === "GET" && /\/classrooms\/[^/]+\/records/.test(path)) return { items: RECORDS() };
  if (method !== "GET") return {}; // 시연 중 저장·삭제가 팀 서버에 가지 않게
  for (const [re, make] of GET) if (re.test(path)) return structuredClone(make(path));
  return undefined;
}


/* ── 팀 서버 기준 자료(12/18): 식단표·급식 참고 사진·아이 사진을 팀 저장소 시드 그대로 쓴다 ──
   서버 연결 때는 이 파일만 끄면(?mock=0) 같은 API(29 식단표, 76·77 급식 사진, 75 프로필 사진)로 진짜 값이 들어온다 */
const FIX = "../../../../data/fixtures/kg-demo-01";
const MENU_MD = import.meta.glob("../../../../data/fixtures/kg-demo-01/menu/MN-{*-W[0-9][0-9],ALLERGY}.md", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const MEAL_URL = import.meta.glob("../../../../data/fixtures/kg-demo-01/meal_photos/*.webp", { query: "?url", import: "default", eager: true }) as Record<string, string>;
const FACE_URL = import.meta.glob("../../../../data/fixtures/kg-demo-01/profile_photos/*.jpg", { query: "?url", import: "default", eager: true }) as Record<string, string>;
import MEAL_JSON from "../../../../data/fixtures/kg-demo-01/meal_photos/meal_photos.json";
void FIX;

const front = (md: string) => {
  const m = md.match(/^---\n([\s\S]*?)\n---\n([\s\S]*)$/);
  const meta: Record<string, string> = {};
  (m?.[1] ?? "").split("\n").forEach((l) => { const i = l.indexOf(":"); if (i > 0) meta[l.slice(0, i).trim()] = l.slice(i + 1).trim().replace(/^"|"$/g, ""); });
  return { meta, body: m?.[2] ?? md };
};
export const MENU_DOCS = Object.values(MENU_MD).map((md) => {
  const { meta, body } = front(md);
  return { id: `menu-${meta.id}`, title: meta.title, doc_type: "menu", status: "active", effective_from: meta.effective_from, effective_to: null, ingest_status: "succeeded", chunk_count: 1, chunks: [{ index: 0, location: "1쪽", content: body, suspicious: false }] };
});
type MealRow = { date: string; lunch: string; main_dish: string; file: string };
const mealPhotos = (path: string) => {
  const q = new URL(path, "http://x").searchParams;
  const from = q.get("from") ?? "", to = q.get("to") ?? "";
  return { items: (MEAL_JSON as MealRow[]).filter((r) => r.date >= from && r.date <= to).map((r) => ({ meal_date: r.date, main_dish: r.main_dish, file_url: `/api/v1/meal-photos/${r.date}/file` })) };
};
const FACES = Object.keys(FACE_URL).sort();
/** 사진 파일 요청(fetchBlobUrl)을 팀 저장소 시드 파일로 돌려준다. 목데이터가 아니면 undefined */
export function mockFile(path: string): string | undefined {
  if (!MOCK_ON) return undefined;
  const meal = path.match(/^\/api\/v1\/meal-photos\/(\d{4}-\d{2}-\d{2})\/file/);
  if (meal) return Object.entries(MEAL_URL).find(([k]) => k.endsWith(`/${meal[1]}.webp`))?.[1];
  const pp = path.match(/^\/api\/v1\/post-photos\/([^/]+)\/file/);
  if (pp) return POSTED[pp[1]];
  const up = path.match(/^\/api\/v1\/class-photos\/(up-\d{3})\/file/);
  if (up) return UPLOADED.find((u) => u.id === up[1])?.url;
  const cp = path.match(/^\/api\/v1\/class-photos\/(cp-\d{3})\/file/);
  if (cp) { const f = SCENES.find(([id]) => id === cp[1])?.[1]; return Object.entries(SCENE_URL).find(([k]) => k.endsWith(`/${f}.jpg`))?.[1]; }
  const face = path.match(/^\/api\/v1\/children\/([0-9a-f-]+)\/profile-photo/);
  if (face) return FACE_URL[FACES.find((k) => k.endsWith(`/${face[1]}.jpg`)) ?? ""];
  return undefined;
}

/* 원 일정(API 63): 팀 시드 일정표(data/fixtures/kg-demo-01/schedule)의 "| MM-DD(요일) | 내용 | 대상 |" 줄을 읽는다.
   서버는 자료 전체에서 날짜를 뽑지만(extract_facts), 목데이터는 표 줄만 읽어 같은 모양(CalendarItem)으로 돌려준다 */
const SCHEDULE_MD = import.meta.glob("../../../../data/fixtures/kg-demo-01/{schedule/SC-*,notice/NT-*}.md", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const CALENDAR_DOCS = Object.values(SCHEDULE_MD).map((md) => {
  const { meta, body } = front(md);
  return {
    id: `doc-${meta.id}`, title: meta.title, doc_type: meta.doc_type,
    status: "active", effective_from: meta.effective_from, effective_to: meta.effective_to || null,
    ingest_status: "succeeded", chunk_count: 1,
    chunks: [{ index: 0, location: "본문", content: body, suspicious: false }],
  };
});
type Ev = { date: string; end_date: string | null; title: string; document_id: string; document_title: string; location: string };
const ymd = (y: string | number, m: string | number, d: string | number) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
const SCHEDULE: Ev[] = Object.values(SCHEDULE_MD).flatMap((md) => {
  const { meta, body } = front(md);
  const y = Number(meta.effective_from?.slice(0, 4) ?? 2026), m0 = Number(meta.effective_from?.slice(5, 7) ?? 1);
  const base = { document_id: `doc-${meta.id}`, document_title: meta.title };
  const out: Ev[] = [];
  /* 표 줄: | 12-18(금) | 재롱잔치 (장소) | 또는 | 2026-12-26(토) ~ 2027-01-03(일) | 겨울방학 | */
  for (const m of body.matchAll(/^\|\s*\**(?:(\d{4})-)?(\d{2})-(\d{2})\([^)]+\)(?:\s*~\s*(?:(\d{4})-)?(\d{2})-(\d{2})\([^)]+\))?\**\s*\|([^|]+)\|/gm)) {
    const yy = m[1] ? Number(m[1]) : Number(m[2]) < m0 ? y + 1 : y;
    const raw = m[7].replace(/\*\*/g, "").trim();
    out.push({ ...base, date: ymd(yy, m[2], m[3]), end_date: m[5] ? ymd(m[4] ?? yy, m[5], m[6]) : null, title: raw.replace(/\s*\(.*\)\s*$/, ""), location: raw.match(/\(([^)]*)\)/)?.[1] ?? "" });
  }
  /* 글 줄: - 겨울방학: **2026년 12월 24일(목) ~ 2027년 1월 3일(일)** */
  for (const m of body.matchAll(/^- ([^:\n]+): \**(\d{4})년 (\d{1,2})월 (\d{1,2})일\([^)]+\)(?:\s*~\s*(\d{4})년 (\d{1,2})월 (\d{1,2})일\([^)]+\))?/gm))
    out.push({ ...base, date: ymd(m[2], m[3], m[4]), end_date: m[5] ? ymd(m[5], m[6], m[7]) : null, title: m[1].trim(), location: "" });
  return out;
});
/* 서버 core/calendar.py merged()와 같은 규칙: 같은 이름(띄어쓰기 무시)을 다른 자료가 2주 안의 다른 날로 적으면 conflict */
function calendar(path: string) {
  const q = new URL(path, "http://x").searchParams;
  const from = q.get("from") ?? "", to = q.get("to") ?? "";
  const key = (e: Ev) => e.title.replace(/\s+/g, "");
  const rows = SCHEDULE.filter((e) => e.date <= to && (e.end_date ?? e.date) >= from);
  const groups = new Map<string, Ev & { sources: { document_id: string; document_title: string; location: string }[]; conflict: boolean; conflict_dates: string[] }>();
  for (const e of rows.sort((a, b) => a.date.localeCompare(b.date))) {
    const g = groups.get(`${e.date}|${e.end_date}|${key(e)}`) ?? { ...e, sources: [], conflict: false, conflict_dates: [] };
    if (!g.sources.some((x) => x.document_id === e.document_id)) g.sources.push({ document_id: e.document_id, document_title: e.document_title, location: e.location });
    groups.set(`${e.date}|${e.end_date}|${key(e)}`, g);
  }
  const all = [...groups.values()];
  for (const g of all) {
    const days = all.filter((o) => o !== g && key(o) === key(g) && o.date !== g.date && Math.abs(Date.parse(o.date) - Date.parse(g.date)) <= 14 * 864e5 && o.sources.some((s) => !g.sources.some((t) => t.document_id === s.document_id))).map((o) => o.date);
    g.conflict = days.length > 0; g.conflict_dates = days;
  }
  return { items: all };
}

/* 받은함 카드 한 건(API: 카드 상세). 답변 AI 초안·근거(EvidenceView)·검사 결과는 팀 시드 문서 문장 그대로 인용 */
const EV = (document_title: string, location: string, quote: string, effective_from: string) => ({ document_title, location, quote, effective_from, is_current: true });
const DETAIL: Record<string, { summary: string; body: string; draft: string; check: { passed: boolean; issues: { field: string; problem: string }[] } | null; evidence: ReturnType<typeof EV>[]; risk?: string }> = {
  k1: { summary: "무릎 다친 일 설명 요청", body: "오늘 아이 무릎에 상처가 있던데 어떻게 된 건지 알려 주세요.", draft: "", check: null, evidence: [], risk: "아이 다친 일이라 원장님께도 함께 전달됐어요. 다친 경위는 선생님만 알 수 있어 답변 AI가 초안을 쓰지 않았어요." },
  k2: { summary: "다음 주 준비물", body: "다음 주에 챙겨 보낼 준비물이 있을까요?", draft: "다음 주(12/21~12/23)에는 물통과 원 가방을 챙겨 주세요. 크리스마스 행사 선물은 1만 원 이내로 이름과 반을 적어 오늘(12/18)까지 보내 주시면 돼요.",
    check: { passed: true, issues: [{ field: "날짜", problem: "선물 마감이 오늘(12/18)이에요. 날짜가 맞는지 확인해 주세요." }] },
    evidence: [EV("별빛반 12월 주간 활동 계획", "12월 4주", "선물은 1만 원 이내(가상), 이름과 반을 적어 12/18(금)까지 보내 주세요. 물통·원 가방도 챙깁니다.", "2026-12-01"), EV("크리스마스 행사 안내", "1쪽", "날짜: 2026년 12월 23일(수) 오전 10:00", "2026-12-01")] },
  k3: { summary: "상담 신청 · 오늘 16:00", body: "아이 친구 관계로 상담을 받고 싶어요. 오늘 16:00 화상 가능할까요?", draft: "네, 오늘 16:00에 화상 상담으로 뵐게요. 시간이 되면 알림으로 연결 주소를 보내 드릴게요.", check: { passed: true, issues: [] },
    evidence: [EV("바쁜 시간", "오늘", "16:00에는 등록된 바쁜 시간이 없어요.", "2026-12-18")] },
};
const cardDetail = (path: string) => {
  const id = path.split("?")[0].split("/").pop() ?? "k2";
  const all = [...Object.values(CARD_ITEMS).flat(), card("k8", "inquiry", "알림장 답장", NAMES[2])] as { id: string; child_name: string; request_type: string; status: string; status_label: string }[];
  const c = all.find((x) => x.id === id) ?? all[1];
  const d = DETAIL[id] ?? (id === "k8" ? { summary: "알림장 답장", body: REPLY_BODY[2], draft: "문의해 주셔서 감사합니다. 준비물을 확인해 안내드릴게요.", check: null, evidence: [] } : null) ?? { summary: (c as unknown as { title: string }).title, body: "확인 부탁드려요.", draft: "", check: null, evidence: [] };
  return {
    card: { id, status: c.status, version: 1, kind: id === "k3" ? "consult_slots" : "reply", summary: d.summary, draft: { text: d.draft, ...(d.risk ? { risk_reason: d.risk } : {}) }, check_result: d.check, check_attempts: d.check ? 1 : 0, status_label: c.status_label, note_batch: null },
    request: { id: id === "k8" ? "r-t-2" : `r-${id}`, type: c.request_type, child_name: c.child_name, body: d.body, created_at: at("10:12") },
    messages: [{ id: 1, sender_type: "parent", sender_role: "guardian", body: d.body, created_at: at("10:12") }],
    evidence: d.evidence, warnings: [], rule: null, director_instruction: null,
    parent_choices: id === "k3" ? [{ slot_id: 31, period: { start: `${DAY}T16:00:00+09:00`, end: `${DAY}T16:30:00+09:00` }, room: "화상", chosen_at: at("10:12"), hold_expires_at: at("18:00") }, { slot_id: 32, period: { start: `${DAY}T17:00:00+09:00`, end: `${DAY}T17:30:00+09:00` }, room: "대면 · 별빛반", chosen_at: at("10:12"), hold_expires_at: at("18:00") }] : [],
    timeline: [["created", "parent", null, "10:12"], ["classified", "agent", "답변 AI", "10:12"], ["drafted", "agent", "답변 AI", "10:13"], ...(d.check ? [["checked", "agent", "답변 AI", "10:13"]] : [])].map(([action, actor_type, agent_name, t], i) => ({ id: i + 1, action, actor_type, agent_name, request_id: null, card_id: null, actor_id: null, from_status: null, to_status: null, detail: {}, created_at: at(t as string) })), // API EventView
  };
};

/* 오늘 반 사진(API: 반 사진 하루치 PhotoDay). 사진은 팀 시드 virtual_photos. 누가 나왔는지는 baseline.json의 truth를 따른다.
   사진 AI(agents/photos)는 흐린 사진을 blurry로 빼고, 자신 있는 얼굴은 아이별 묶음(children)에 넣고, 애매한 얼굴만 review(ambiguous)로 보낸다 */
const SCENE_URL = import.meta.glob(["../../../../data/fixtures/virtual_photos/scenes/{solo-001,solo-005,solo-009,solo-013,solo-017,solo-021,group-001,small_group-001}.jpg", "../../../../data/fixtures/virtual_photos/blurry/blurry-001.jpg"], { query: "?url", import: "default", eager: true }) as Record<string, string>;
const KID_OF = (key: string) => key === "SEED-HANEUL" ? KIDS.find((k) => k.name === "하늘")!.id : `00000000-0000-4000-8000-0000000054${key.slice(3)}`;
/* [사진 id, 파일, 얼굴마다 [아이, 얼굴 상자 x1,y1,x2,y2(원본 픽셀, face_embeddings.json)], 애매한 얼굴(아이)] — 얼굴 순서와 아이는 baseline.json 기준 */
type Fc = [string, [number, number, number, number]];
const SCENES: [string, string, Fc[], string?][] = [
  ["cp-001", "solo-001", [["C4-01", [232.9, 354.1, 400.1, 558.6]]]],
  ["cp-002", "group-001", [["C4-13", [333.8, 319.8, 440.0, 442.6]], ["C4-02", [783.7, 317.5, 889.0, 440.1]], ["C4-16", [158.6, 291.5, 277.9, 414.1]], ["C4-03", [965.5, 331.0, 1076.3, 473.3]], ["SEED-HANEUL", [577.0, 337.5, 670.1, 447.9]]]],
  ["cp-003", "solo-005", [["C4-02", [568.2, 140.3, 664.5, 267.5]]]],
  ["cp-004", "small_group-001", [["C4-18", [724.2, 134.8, 849.7, 304.6]], ["C4-11", [277.0, 200.5, 384.6, 366.3]]], "C4-18"],
  ["cp-005", "solo-009", [["C4-03", [460.3, 197.7, 553.0, 300.5]]]],
  ["cp-006", "solo-013", [["C4-04", [372.0, 141.5, 537.7, 359.3]]]],
  ["cp-007", "solo-017", [["C4-05", [689.2, 111.5, 828.1, 295.1]]]],
  ["cp-008", "solo-021", [["C4-06", [580.9, 179.8, 699.5, 349.9]]], "C4-06"],
  ["cp-009", "blurry-001", []],
];
const BLURRY = ["cp-009"];
const UPLOADED: { id: string; url: string; type: string; size: number }[] = [];
const PUBLISHED = new Set<string>();
const FACE_DONE: Record<string, string | null> = {};
const photoDay = () => {
  const groups = new Map<string, string[]>();
  for (const [id, , fs, amb] of SCENES) for (const [k] of fs) if (k !== amb || id in FACE_DONE) { const c = KID_OF(k); groups.set(c, [...(groups.get(c) ?? []), id]); }
  return {
    items: [...SCENES.map(([id]) => ({ id, classroom_id: CLASS, taken_on: DAY, status: BLURRY.includes(id) ? "blurry" : PUBLISHED.has(id) ? "published" : "ready",
      faces: (SCENES.find((x) => x[0] === id)?.[2] ?? []).map(([k, box], j) => { const amb = SCENES.find((x) => x[0] === id)?.[3] === k && !(id in FACE_DONE);
        return { id: amb ? `face-${id}` : `f-${id}-${j}`, box, det: 0.97, decision: amb ? "ambiguous" : "auto", child_id: amb ? null : id in FACE_DONE && SCENES.find((x) => x[0] === id)?.[3] === k ? FACE_DONE[id] : KID_OF(k), candidates: [], decided_by: null, decided_at: null }; }), media_type: "image/jpeg", size_bytes: 120000, blur_score: BLURRY.includes(id) ? 0.12 : 0.8, file_url: `/api/v1/class-photos/${id}/file` })),
      ...UPLOADED.map((u) => ({ id: u.id, classroom_id: CLASS, taken_on: DAY, status: PUBLISHED.has(u.id) ? "published" : "ready", faces: [], media_type: u.type, size_bytes: u.size, blur_score: null, file_url: `/api/v1/class-photos/${u.id}/file` }))],
    children: [...groups].map(([child_id, photo_ids]) => ({ child_id, photo_ids })),
    blurry: BLURRY,
    unclassified: UPLOADED.map((u) => u.id),
    review: SCENES.filter(([id, , , amb]) => amb && !(id in FACE_DONE)).map(([id, , fs, amb], i) => ({ id: `face-${id}`, photo_id: id, box: fs.find(([k]) => k === amb)![1], det: 0.97, decision: "ambiguous", child_id: null, decided_by: null, decided_at: null,
      candidates: [{ child_id: KID_OF(amb!), percent: 41 - i * 4 }, { child_id: KIDS[(i + 9) % 20].id, percent: 27 - i }, { child_id: KIDS[(i + 14) % 20].id, percent: 12 }] })),
  };
};

/* 반 피드(API: GET/POST classrooms/{id}/posts PostView, 댓글 CommentView). 글쓴이는 author_id만 온다. 사진은 반 사진 시드를 쓴다 */
const ME = "__me__"; /* 목데이터: 로그인한 선생님 글 표시용. 화면은 session user id와 비교한다 */
const PH = (post: string, ids: string[]) => ids.map((cp, i) => ({ id: `${post}-p${i}`, post_id: post, media_type: "image/jpeg", size_bytes: 120000, created_at: at("11:20"), file_url: `/api/v1/class-photos/${cp}/file` }));
const FEED: { id: string; author_id: string; body: string; created_at: string; photos: ReturnType<typeof PH>; like_count: number; liked_by_me: boolean; comments: { id: string; body: string; author_label: string; created_at: string; can_delete: boolean }[] }[] = [
  { id: "post-1", author_id: ME, body: "오늘 바깥놀이에서 낙엽을 모았어요. 크기 순서대로 늘어놓고 가장 작은 잎에 이름도 붙여 줬어요.", created_at: at("11:20"), photos: PH("post-1", ["cp-002", "cp-001", "cp-003", "cp-005"]), like_count: 12, liked_by_me: false,
    comments: [{ id: "c1", body: "아이가 집에 와서 낙엽 이야기를 계속했어요. 고맙습니다.", author_label: "나래 보호자", created_at: at("12:02"), can_delete: true }, { id: "c2", body: "사진 잘 봤어요!", author_label: "다온 보호자", created_at: at("12:30"), can_delete: true }] },
  { id: "post-2", author_id: "t-2", body: "친구들과 동그랗게 앉아 그림책을 읽었어요.", created_at: new Date(Date.now() - 26 * 3600e3).toISOString(), photos: PH("post-2", ["cp-004", "cp-006"]), like_count: 8, liked_by_me: true, comments: [] },
];
const POSTED: Record<string, string> = {};
const postView = (f: (typeof FEED)[number], me: string) => ({ id: f.id, lane: "class", classroom_id: CLASS, author_id: f.author_id === ME ? me : f.author_id, body: f.body, status: "published", created_at: f.created_at, photos: f.photos, share_neighborhood: false, like_count: f.like_count, liked_by_me: f.liked_by_me, comment_count: f.comments.length });
const myId = () => { try { return (JSON.parse(localStorage.getItem("yuchion.user") ?? sessionStorage.getItem("yuchion.user") ?? "{}") as { id?: string }).id ?? ""; } catch { return ""; } };

/* AI에게 묻기(API: POST /staff/ask → StaffAskOut). 답과 근거는 팀 시드 문서 문장 */
const ASK: Record<string, { answer: string; evidence: ReturnType<typeof EV>[] }> = {
  "금요일 점심에 견과류 들어간 메뉴 있어?": { answer: "이번 주 금요일(12/18) 점심은 채소볶음밥, 유부국, 동그랑땡, 오이무침, 배추김치예요. 견과류(⑭ 호두) 표시가 있는 메뉴는 없어요.",
    evidence: [EV("12월 3주 점심 식단표·오후 간식 (12/14~12/18)", "1쪽", "| 12-18(금) | 채소볶음밥①, 유부국⑤, 동그랑땡①⑥, 오이무침, 배추김치 | 귤, 떡 |", "2026-12-07"), EV("알레르기 유발 식품 표시 및 대체식 안내", "1쪽", "알레르기 유발 식품 번호: ①난류 ②우유 ⑤대두 ⑥밀 ⑨새우 ⑬땅콩 ⑭호두(견과류)", "2026-09-01")] },
  "대체식은 어떻게 해?": { answer: "입학 때 제출한 알레르기 정보를 바탕으로 대체식을 줘요. 새로 알게 된 알레르기는 진단서와 함께 담임에게 알려 달라고 안내돼 있어요.",
    evidence: [EV("알레르기 유발 식품 표시 및 대체식 안내", "1쪽", "입학 때 제출한 알레르기 정보를 바탕으로 대체식을 제공합니다. 새로 알게 된 알레르기는 진단서와 함께 담임에게 알려 주세요.", "2026-09-01")] },
  "다음 원 일정": { answer: "다음 원 일정은 12/22(화) 10:00 12월 생일잔치, 12/23(수) 10:00 크리스마스 행사예요. 12/25(금) 성탄절은 휴원해요.",
    evidence: [EV("12월 가정통신문 — 행사 일정·휴원일·재원 신청", "1쪽", "12월 생일잔치는 마지막 금요일이 휴원이라 12/22(화) 10:00 각 반에서 합니다.", "2026-11-27"), EV("12월 가정통신문 — 행사 일정·휴원일·재원 신청", "1쪽", "12/25(금) 성탄절은 휴원하며, 12월 재량 휴업은 없습니다.", "2026-11-27")] },
  "겨울방학 언제야?": { answer: "자료마다 날짜가 달라요. 겨울방학 안내는 12/24, 2학기 학사 일정표는 12/26 시작으로 적혀 있어요. 어느 날이 맞는지 원에 확인해 주세요.",
    evidence: [EV("겨울방학 안내", "1쪽", "겨울방학: 2026년 12월 24일(목) ~ 2027년 1월 3일(일)", "2026-11-02"), EV("2학기 학사 일정표", "1쪽", "| 2026-12-26(토) ~ 2027-01-03(일) | 겨울방학 | 전체 |", "2026-09-01")] },
};
/* /staff/ask 근거는 StaffEvidence 모양(document_id·title·location·effective_date, 인용 없음) */
const staffEv = (e: ReturnType<typeof EV>, i: number) => ({ document_id: `doc-ask-${i}`, title: e.document_title, location: e.location, effective_date: e.effective_from });
const ask = (init?: RequestInit) => {
  const q = String((JSON.parse(String(init?.body ?? "{}")) as { question?: string }).question ?? "").trim();
  const a = ASK[q];
  return a ? { answer: a.answer, evidence: a.evidence.map(staffEv), conflict: q.includes("겨울방학") } : { answer: "찾은 자료가 없어요. 원 자료에 없는 내용이라 답하지 않았어요.", evidence: [], conflict: false };
};
