/* 학부모 v2 · 유치온 친구. 캔버스 P5(종류 고르기) · P12(보내기 전에 확인) 형태 그대로.
   공용 인계 12/22 '학부모 화면 설계 기준'을 따른다:
   - 아이와 날짜를 입력창 가까이 표시하고, 다자녀는 보내기 전에 아이를 확인한다.
   - 질문은 AI(POST /parent/ask)가 무엇을·언제 것을 찾을지만 정하고, 내용은 기존 API의 기록 그대로 보여 준다(BuddyFound). 기록에 없으면 없다고 말하고 '선생님께 묻기'로 잇는다.
     AI를 못 쓰면(동의 없음·실패·8초 넘김) 아래 낱말 대역으로 내려가고, '이번 주·어제·12월 22일' 같은 날짜는 코드가 읽는다.
   - 선생님께 보낼 요청은 확인 카드로 보여 주고, 보호자가 누른 뒤 접수한다. 접수 응답이 온 뒤에만 '선생님께 전했어요'.
   - 투약 양·시간은 보호자가 쓴 그대로 보낸다(짐작하지 않음). */
import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import { useNoteReply } from "@/api/notes";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { TYPE_LABEL, useCreateRequest, usePickupGuardians, type CareInput, type RequestType } from "@/api/requests";
import { kstDate } from "@/api/staff";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { BUDDY, md, useChild, useNotesOn } from "./data";
import { dayName, Found, type Plan, type What } from "./BuddyFound";

type Kind = RequestType | "reply";
const KINDS: RequestType[] = ["inquiry", "consultation", "complaint", "medication", "pickup"];
const ASK: Record<Kind, string> = {
  inquiry: "궁금한 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  consultation: "상담하고 싶은 내용과 편한 때를 적어 주세요. 고를 수 있는 시간이 나오면 알려 드려요.",
  complaint: "불편했던 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  medication: "약에 대해 알려 주세요. 약 이름, 양, 먹일 시간이 있으면 같이 적어 주세요.",
  pickup: "누가 언제 데리러 오는지 알려 주세요.",
  reply: "선생님께 남길 답장을 적어 주세요.",
};
const FORM: Partial<Record<Kind, string>> = {
  medication: "약 이름, 양, 먹일 시간을 적어 주세요. 선생님이 확인한 뒤 먹여요.",
  pickup: "누가 언제 데리러 오는지 적어 주세요.",
};
const CARE: Partial<Record<Kind, { key: keyof CareInput; label: string; ph: string }[]>> = {
  medication: [{ key: "medication_name", label: "약", ph: "예: 감기 시럽" }, { key: "medication_dose", label: "양", ph: "약 봉투에 적힌 대로" }, { key: "medication_time", label: "시간", ph: "예: 점심 먹은 뒤" }],
  pickup: [{ key: "pickup_name", label: "오는 분", ph: "예: 김미영" }, { key: "pickup_relation", label: "관계", ph: "예: 할머니" }, { key: "pickup_time", label: "시간", ph: "예: 16:30" }],
};
/** 받침이 있으면 '으로'(상담·민원·투약), 없으면 '로'(문의·귀가) */
const ro = (w: string) => { const c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c % 28 !== 0 && c % 28 !== 8 ? "으로" : "로"; };
/* 자주 쓰는 값은 눌러서 넣는다(12/22 성주 C안). 약의 양은 약 봉투대로 적어야 해서 칩이 없다.
   오는 분은 등록된 인계자를 먼저 보여 주고(고르면 pickup_guardian_id), 관계는 흔한 말만 */
const QUICK: Partial<Record<keyof CareInput, string[]>> = {
  medication_time: ["점심 먹은 뒤", "간식 먹은 뒤", "낮잠 자기 전"],
  pickup_relation: ["엄마", "아빠", "할머니", "할아버지", "이모"],
  pickup_time: ["15:30", "16:00", "16:30", "17:00"],
};
/* AI를 못 쓸 때의 대역: 알림장에서 찾아 답할 질문과, 그때 볼 것 */
const LOOKUP: { re: RegExp; what: What }[] = [
  { re: /먹|간식|점심|식사|식단|밥/, what: "meal" },
  { re: /준비물|챙겨|가져/, what: "supplies" },
  { re: /투약|약 먹|약은/, what: "medication" },
  { re: /하원했|귀가했/, what: "pickup" },
  { re: /어땠|오늘 하루|지내|지냈|친구|놀|활동|알림장/, what: "child_day" },
];
const DOW = "월화수목금토일";
/** 대역의 날짜 읽기. 이번 주·지난주·어제·그저께·내일·월요일·12월 22일·12/22. 못 읽으면 null(기본 날) */
function ruleRange(t: string, today: string): [string, string] | null {
  const add = (d: string, n: number) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
  const monday = add(today, -((new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7));
  if (/지난\s?주/.test(t)) return [add(monday, -7), add(monday, -1)];
  if (/이번\s?주|요\s?며칠/.test(t)) return [monday, today];
  if (/그저께|그제/.test(t)) return [add(today, -2), add(today, -2)];
  if (/어제/.test(t)) return [add(today, -1), add(today, -1)];
  if (/내일/.test(t)) return [add(today, 1), add(today, 1)];
  const m = t.match(/(1[0-2]|0?[1-9])\s*(?:월\s*|\/)(3[01]|[12]\d|0?[1-9])/);
  if (m) { const d = `${today.slice(0, 4)}-${m[1].padStart(2, "0")}-${m[2].padStart(2, "0")}`; return [d, d]; }
  const w = t.match(/([월화수목금])요일/);
  if (w) { const d = add(monday, DOW.indexOf(w[1])); return [d, d]; }
  return null;
}
/* 선생님께 전할 일이 분명할 때만 요청으로 정리한다. 그냥 묻는 말은 알림장에서 먼저 찾는다 */
function intent(t: string): RequestType | null {
  if (/약을? ?(보내|먹여|챙겨)|시럽|해열|연고|투약 ?(요청|부탁)/.test(t)) return "medication";
  if (/데리러|픽업|하원 ?(때|시간)|다른 분이|일찍 (가|데려)/.test(t)) return "pickup";
  if (/상담|면담/.test(t)) return "consultation";
  if (/불편|속상|항의|민원|다쳤|다친/.test(t)) return "complaint";
  if (/선생님(께|한테|에게)? ?(여쭤|물어|전해|말씀)/.test(t)) return "inquiry";
  return null;
}
const OFFER: Record<Kind, string> = {
  inquiry: "선생님께 이렇게 여쭤볼까요?",
  consultation: "상담 요청을 선생님께 보낼까요?",
  complaint: "불편했던 점을 선생님께 전할까요?",
  medication: "적어 주신 글로 보낼게요. 약 이름, 양, 시간을 칸에도 적어 주시면 선생님이 더 빨리 확인해요.",
  pickup: "귀가 요청으로 정리했어요. 오는 분과 시간을 확인해 주세요.",
  reply: "선생님께 이렇게 답장할까요?",
};

type Turn = { id: number; me?: string; them?: ReactNode; draft?: { kind: Kind; body: string; date?: string | null } };

export default function BuddyV2() {
  const [params] = useSearchParams();
  const noteDate = params.get("note");
  const date = noteDate ?? kstDate(0);
  const { child, kids, pick } = useChild();
  const notes = useNotesOn(date);
  const note = notes.data?.find((n) => n.child_id === child?.id);
  const asked = params.get("type");
  const prev = params.get("prev"); /* #681 5번: 끝난 요청에 이어서 새로 말하면 앞 요청을 같이 보낸다 */
  const first: Kind | null = KINDS.find((k) => k === asked) ?? null;
  /* 종류를 미리 정한 경우(요청 탭의 '상담 신청' 등)에만 다음 한 마디를 그 종류로 정리한다 */
  /* 홈 하원·투약 칸의 [부탁하기](form=1): 한 마디 묻지 않고 보내기 전 확인 칸을 바로 연다(12/23 성주) */
  const form = first != null && params.get("form") === "1";
  const [kind, setKind] = useState<Kind | null>(form ? null : first);
  const [turns, setTurns] = useState<Turn[]>(() => (form && first ? [{ id: 0, them: FORM[first] ?? ASK[first] }, { id: 1, draft: { kind: first, body: "" } }] : first ? [{ id: 0, them: ASK[first] }] : []));
  const [used, setUsed] = useState<string[]>([]);
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const [thread, setThread] = useState<string | null>(null);
  const id = useRef(2);
  const end = useRef<HTMLDivElement>(null);
  const said = useRef<string[]>([]); /* 이 대화에서 앞서 쓴 글(최대 3개). '그날' 같은 말을 AI가 풀 때만 쓴다 */
  const talk = useRef(0); /* 지금 대화 번호. 아이를 바꾸거나 새로 시작하면 늘어나고, 앞 대화에서 기다리던 답은 버린다(첫째 부탁이 둘째 카드로 가지 않게) */
  const input = useRef<HTMLInputElement>(null);
  const name = child ? nameI(child.display_name) : "아이";
  const suggest = (noteDate ? ["선생님께 답장 쓸게요", `오늘 ${name}는 어땠어?`, "오늘 뭐 먹었어?", "내일 준비물이 뭐야?"] : [`오늘 ${name}는 어땠어?`, "오늘 뭐 먹었어?", "내일 준비물이 뭐야?", "선생님과 상담하고 싶어", "약을 보내려고 해요", "하원 때 다른 분이 가요"]).filter((q) => !used.includes(q));

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, typing]);
  /* 아이를 바꾸면 쓰던 대화를 새 아이 대화에 섞지 않는다 */
  const switchKid = (k: string) => { if (k === child?.id) return; talk.current++; setTyping(false); pick(k); setTurns([]); setUsed([]); setKind(null); setText(""); setThread(null); said.current = []; };
  /* '다른 내용 새로 말하기': 보낸 요청은 요청 탭에 남기고 대화를 새로 시작한다 */
  const restart = () => { talk.current++; setTyping(false); setThread(null); setTurns([]); setUsed([]); setKind(null); setText(""); said.current = []; };

  const add = (ts: Omit<Turn, "id">[]) => setTurns((x) => [...x.filter((t) => !t.draft), ...ts.map((t) => ({ ...t, id: id.current++ }))]);
  const later = (ts: Omit<Turn, "id">[]) => { const now = talk.current; setTyping(true); window.setTimeout(() => { if (talk.current !== now) return; setTyping(false); add(ts); }, 480); };
  const offer = (k: Kind, body: string) => later([{ them: OFFER[k] }, { draft: { kind: k, body } }]);
  /* 찾아봤는데 하나도 없을 때만 확인 카드를 띄운다(찾은 답 아래에는 늘 작은 '선생님께 묻기'가 있다) */
  const empty = (q: string) => () => add([{ them: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾지 못했어요. 선생님께 여쭤볼까요?" }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } }]);

  /** AI가 고른 계획. AI를 못 쓰면 낱말 대역으로 같은 모양을 만든다 */
  const planFor = async (q: string): Promise<Plan> => {
    const recent = said.current.slice(-3);
    said.current = [...said.current, q].slice(-3);
    let ai: Plan | null = null;
    try {
      ai = await api<Plan>("/api/v1/parent/ask", { method: "POST", signal: AbortSignal.timeout(8000), body: JSON.stringify({ child_id: child!.id, text: q, recent, opened_note_date: noteDate }) });
    } catch { /* 아래 대역으로 */ }
    if (ai?.source === "ai") return ai;
    const hit = LOOKUP.find((l) => l.re.test(q));
    const [from, to] = ruleRange(q, kstDate(0)) ?? [date, date];
    const want = intent(q);
    return { source: "rule", look: hit ? [{ what: hit.what, from, to }] : [], send: want ? { type: want, date: null } : ai?.send ?? null, risk_level: ai?.risk_level ?? "normal" };
  };

  const respond = (q: string) => {
    setTurns((x) => [...x, { id: id.current++, me: q }]);
    if (q === "선생님께 답장 쓸게요") { setKind("reply"); return later([{ them: ASK.reply }]); }
    if (kind) { const k = kind; setKind(null); return offer(k, q); }
    if (/^(선생님과 )?상담하고 싶어$|^약을 보내려고 해요$|^하원 때 다른 분이 가요$/.test(q)) { const k = intent(q)!; setKind(k); return later([{ them: ASK[k] }]); }
    if (!child) return later([{ them: "아이 정보를 불러오고 있어요. 잠시 뒤 다시 말해 주세요." }]);
    setTyping(true);
    const now = talk.current;
    void planFor(q).then((p) => {
      if (talk.current !== now) return;
      const out: Omit<Turn, "id">[] = [];
      const send = p.send ? { kind: p.send.type as Kind, body: q, date: p.send.date } : null;
      if (p.risk_level === "urgent" && send) {
        /* 다쳤다·아프다는 보여 주기보다 선생님께 먼저 전한다 */
        out.push({ them: "선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요." }, { draft: send });
      } else {
        /* 찾을 것이 여럿이면 모두 비었을 때 한 번만 확인 카드를 띄운다. 전할 일이 있으면 그 카드가 이미 있다 */
        let left = p.look.length;
        const each = send ? undefined : () => { if (--left === 0) empty(q)(); };
        p.look.forEach((l) => out.push({ them: <Found look={l} child={child} name={name} onAsk={() => offer("inquiry", q)} onEmpty={each} /> }));
        if (send) out.push({ them: OFFER[send.kind] }, { draft: send });
        else if (!p.look.length) out.push({ them: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾을 수 없는 내용이에요. 선생님께 여쭤볼까요?" }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } });
      }
      setTyping(false);
      add(out);
    });
  };
  const tap = (q: string) => { setUsed((u) => [...u, q]); respond(q); };
  const submit = (e: FormEvent) => { e.preventDefault(); const q = text.trim(); if (!q) return; setText(""); respond(q); };
  const last = turns[turns.length - 1];
  const showChips = !typing && suggest.length > 0 && !kind && !last?.draft;

  return (
    <>
      <header className="top">
        <div><h1 className="ttl">묻고 전하기</h1><p className="sub">알림장을 묻거나 선생님께 전할 말을 남겨요</p></div>
      </header>
      <main className="body chat" role="log" aria-live="polite" aria-label="유치온 친구와 나눈 대화" style={{ paddingBottom: "calc(230px + env(safe-area-inset-bottom))" }}>
        <Them>
          <p className="bubble them">
            {noteDate
              ? <>{md(noteDate)} 알림장을 보고 계셨네요.<br />알림장 내용을 묻거나 선생님께 답장을 쓸 수 있어요.</>
              : <>{child ? `${name} 보호자님, ` : ""}안녕하세요.<br />오늘은 무엇이 궁금하세요?</>}
          </p>
        </Them>

        {turns.map((t) => t.me ? <p key={t.id} className="bubble me appear">{t.me}</p> : t.draft ? (
          <Draft key={t.id} kind={t.draft.kind} body={t.draft.body} date={t.draft.date} prev={t.draft.kind === first ? prev : null} note={note} childId={child?.id} childName={child?.display_name}
            onFix={(b) => { setTurns((x) => x.filter((v) => v.id !== t.id)); setText(b); input.current?.focus(); }}
            onSent={(rid, said) => { setTurns((x) => [...x.filter((v) => v.id !== t.id), ...(said ? [{ id: id.current++, me: said }] : [])]); setThread(rid); }} />
        ) : (
          <Them key={t.id} appear><div className="bubble them" style={{ display: "flex", flexDirection: "column", gap: 8 }}>{t.them}</div></Them>
        ))}
        {typing && <Them><span className="bubble them dots" aria-label="입력 중"><i /><i /><i /></span></Them>}
        {thread && <div className="teamfit thread"><RequestThread requestId={thread} embedded onNew={restart} /></div>}
        {showChips && !thread && (
          <div className="chips sugg" role="group" aria-label={turns.length ? "이어서 물어보기" : "자주 묻는 말"}>
            {suggest.map((q) => <button key={q} type="button" className="chip" onClick={() => tap(q)}>{q}</button>)}
          </div>
        )}
        <div ref={end} />
      </main>

      {!thread && <div className="dock">
        <div className="between" style={{ fontSize: 12.5, color: "var(--ink3)" }}>
          <span>{child ? <b style={{ color: "var(--ink2)" }}>{child.display_name}</b> : "아이"} · {md(date)}{kind ? ` · ${kind === "reply" ? "답장" : TYPE_LABEL[kind]}` : ""}</span>
          {kids.length > 1 && (
            <span className="row" style={{ gap: 4 }}>
              {kids.map((k) => <button key={k.id} type="button" className={`chip${k.id === child?.id ? " on" : ""}`} style={{ height: 28, padding: "0 10px", fontSize: 12 }} aria-pressed={k.id === child?.id} onClick={() => switchKid(k.id)}>{k.display_name}</button>)}
            </span>
          )}
        </div>
        <form className="row" style={{ gap: 8 }} onSubmit={submit}>
          <label className="field" style={{ flex: 1, minHeight: 44, display: "flex", alignItems: "center", padding: "0 14px", background: "var(--surface)" }}>
            <input ref={input} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder={kind ? "내용을 적어 주세요" : "무엇이든 물어보세요"} aria-label="유치온 친구에게 말하기" enterKeyHint="send" />
          </label>
          {/* 누르는 순간 입력창 포커스가 빠지면 글자판이 내려가며 자리가 움직여 첫 누름이 빗나갔다(12/24 실물 폰). 포커스를 두고 보낸다 */}
          <button type="submit" className="btn primary" style={{ width: 44, padding: 0 }} disabled={!text.trim()} aria-label="보내기" onMouseDown={(e) => e.preventDefault()}>{Ic.up}</button>
        </form>
      </div>}
    </>
  );
}

function Them({ children, appear }: { children: ReactNode; appear?: boolean }) {
  return (
    <div className={`row${appear ? " appear" : ""}`} style={{ alignItems: "flex-start", gap: 10 }}>
      <img src={BUDDY} alt="" style={{ width: 40, height: 40, flex: "none" }} />
      <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0, maxWidth: "calc(100% - 50px)" }}>{children}</div>
    </div>
  );
}

/** "16:30", "4시 반", "오후 4시 30분", "16시" → "16:30". 아이 하원 시간이라 오전·오후가 없으면 1~7시는 오후로 본다. 못 읽으면 null */
/** 귀가 시간을 어떻게 읽었는지 보내기 전에 보여 준다(4:30이 새벽으로 가지 않았는지 보호자가 확인) */
function TimeRead({ raw }: { raw: string }) {
  const t = toHHMM(raw);
  if (!t) return <p className="small" style={{ margin: "4px 0 0" }}>16:30처럼 적어 주세요</p>;
  const [h, mi] = t.split(":").map(Number);
  return <p className="small" style={{ margin: "4px 0 0" }}>{h < 12 ? "오전" : "오후"} {h % 12 || 12}시{mi ? ` ${mi}분으로` : "로"} 보내요</p>;
}
const KO_HOUR: Record<string, number> = { 한: 1, 두: 2, 세: 3, 네: 4, 다섯: 5, 여섯: 6, 일곱: 7, 여덟: 8, 아홉: 9, 열한: 11, 열두: 12, 열: 10 };
const HOUR = "(\\d{1,2}|열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)";
/** 시간 말 하나: 시·분·반과 바로 뒤의 '전·후'까지("4시 10분 전"). 약 양(2.5ml)은 시간으로 보지 않는다 */
const TIME_SRC = `(오전|오후)?\\s*${HOUR}\\s*(시(?!간)(\\s*(반|\\d{1,2}\\s*분?))?|[:：.]\\d{2}(?!\\s*(ml|밀리|㎖)))(\\s*(am|pm))?(\\s*[전후])?`;
/** 귀가 시간 글을 서버가 받는 HH:MM으로. 시간 말을 끝까지 다 읽었을 때만 답하고, 남은 말이 시간을 더 말하면
 *  ("4시 10분 전", "3시에서 4시 사이") 앞부분만 맞는 답처럼 채우지 않고 null. 뒤의 '쯤·에·까지·데리러 가요'는 시간이 아니라 둔다.
 *  오전·오후가 없으면 한 자리로 쓴 1~7시는 하원 시간이라 오후로 본다("4:30"·"4시 반"·"4시45" → 16:30·16:30·16:45, "07:30"은 그대로) */
function toHHMM(raw: string): string | null {
  let s = raw.replace(/\s+/g, "").toLowerCase();
  s = s.replace(/^(오전|오후)?(열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)시/, (_, ap = "", k: string) => `${ap}${KO_HOUR[k]}시`);
  let h: number, mi: number, ap: string | undefined, one = false;
  let m = s.match(/^(오전|오후)?(\d{1,2})[:：.](\d{2})(am|pm)?/);
  if (m) { ap = m[1] ?? (m[4] === "pm" ? "오후" : m[4] === "am" ? "오전" : undefined); h = +m[2]; mi = +m[3]; one = m[2].length === 1; }
  else if ((m = s.match(/^(\d{2})(\d{2})$/))) { h = +m[1]; mi = +m[2]; }
  else if ((m = s.match(/^(오전|오후)?(\d{1,2})시(반|(\d{1,2})분?)?/))) { ap = m[1]; h = +m[2]; mi = m[3] === "반" ? 30 : m[4] ? +m[4] : 0; one = h <= 9; }
  else return null;
  const rest = s.slice(m[0].length);
  if (/^[\d분전후~\-]/.test(rest) || new RegExp(TIME_SRC, "i").test(rest)) return null;
  if (ap === "오후" && h < 12) h += 12;
  else if (ap === "오전" && h === 12) h = 0;
  else if (!ap && one && h >= 1 && h <= 7) h += 12;
  if (h > 23 || mi > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
}

/** 보호자 글 안의 시간 말("할머니가 4시 반쯤 데리러 가요" → "4시 반"). 없으면 undefined, 시간이 둘 이상이면 null */
function findTime(text: string): string | null | undefined {
  const all = [...text.matchAll(new RegExp(TIME_SRC, "gi"))];
  return all.length === 0 ? undefined : all.length === 1 ? all[0][0].trim() : null;
}

/** P12 '보내기 전에 확인해 주세요' */
function Draft({ kind: first, body: firstBody, date, prev, note, childId, childName, onFix, onSent }: { kind: Kind; body: string; date?: string | null; prev?: string | null; note?: DailyNote; childId?: string; childName?: string; onFix: (body: string) => void; onSent: (requestId: string, said?: string) => void }) {
  const create = useCreateRequest();
  const reply = useNoteReply(note?.id);
  const [kind, setKind] = useState<Kind>(first);
  const [body, setBody] = useState(firstBody);
  /* 글을 고치면 처음 읽은 날을 쓰지 않는다. 서버가 고친 글에서 할 날을 다시 읽는다 */
  const when = body.trim() === firstBody.trim() ? date : null;
  /* 보호자가 한 말에 관계·시간이 있으면 케어 칸에 미리 채운다("할머니가 4시 반쯤 데리러 가요" → 관계 할머니, 시간 16:30). 고칠 수 있다.
     귀가 시간은 서버가 받는 16:30 꼴로, 투약 시간은 자유 글이라 쓴 말 그대로("오후 2시") 넣는다 */
  /* 글에 시간 말이 있는데 다 읽지 못했으면("3시에서 4시 사이") 칸을 비워 두고 몇 시인지 묻는다 */
  const said = findTime(firstBody);
  const unread = first === "pickup" && said !== undefined && !(said && toHHMM(said));
  const [care, setCare] = useState<CareInput>(() => {
    const c: CareInput = {};
    if (first === "pickup") {
      const rel = ["할머니", "할아버지", "엄마", "아빠", "이모", "고모", "삼촌"].find((w) => firstBody.includes(w));
      if (rel) c.pickup_relation = rel;
      const t = said ? toHHMM(said) : null;
      if (t) c.pickup_time = t;
    }
    if (first === "medication" && said) c.medication_time = said;
    return c;
  });
  /* 상담 방식: 선택 기능(화상)이 켜져 있을 때만 고르고 보낸다. 글에 '화상'이라고 썼으면 미리 골라 둔다 */
  const [mode, setMode] = useState<"in_person" | "video">(() => (firstBody.includes("화상") ? "video" : "in_person"));
  const pickMode = kind === "consultation" && SHOW_OPTIONAL_FEATURES;
  const [pickKind, setPickKind] = useState(false);
  const guardians = usePickupGuardians(kind === "pickup" ? childId : undefined).data ?? [];
  const [err, setErr] = useState("");
  const busy = create.isPending || reply.isPending;
  const fail = (e: unknown) => setErr(e instanceof ApiError && e.status === 403 ? "먼저 필수 동의가 필요해요. 전체 › 보호자 동의 내역에서 확인해 주세요." : e instanceof ApiError && e.status === 422 ? (body.trim().length > 2000 ? "글이 너무 길어요. 2000자 안으로 줄여 주세요." : "적은 내용 중 맞지 않는 칸이 있어요. 약·시간 칸을 확인해 주세요.") : "보내지 못했어요. 내용은 그대로 두었어요. 다시 눌러 주세요.");

  const send = () => {
    setErr("");
    if (kind === "reply") {
      if (!note) return setErr("답장할 알림장을 찾지 못했어요.");
      return reply.mutate(body.trim(), { onSuccess: (r) => onSent(r.request_id), onError: fail });
    }
    if (!childId) return setErr("아이 정보를 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요.");
    /* #681 태웅님 6번: 지금 고른 종류의 칸만 보낸다(투약 칸을 쓴 뒤 '문의'로 바꾸면 서버가 거절했다) */
    const allowed = new Set<string>([...(CARE[kind] ?? []).map((f) => f.key), ...(kind === "pickup" ? ["pickup_guardian_id"] : [])]);
    const fields: Record<string, string> = Object.fromEntries(Object.entries(care).filter(([k, v]) => allowed.has(k) && String(v ?? "").trim()).map(([k, v]) => [k, String(v).trim()]));
    /* #681 태웅님 7번: 서버는 귀가 시간을 16:30 꼴로만 받는다. 흔한 말은 바꿔 주고, 못 바꾸면 보내기 전에 알린다 */
    if (fields.pickup_time) {
      const t = toHHMM(fields.pickup_time);
      if (!t) return setErr("귀가 시간은 16:30처럼 적어 주세요.");
      fields.pickup_time = t;
    }
    /* 칸만 채우고 보낼 말을 비워 두면 칸 내용으로 보낼 말을 만든다 */
    const text = body.trim() || (CARE[kind] ?? []).map((f) => fields[f.key]).filter(Boolean).join(" · ");
    if (!text) return setErr(kind === "medication" ? "약 이름이나 보낼 말을 적어 주세요." : "오는 분이나 보낼 말을 적어 주세요.");
    /* 투약·귀가는 그날(care_date)을 같이 보낸다. 다른 종류에는 서버가 받지 않는 칸이다 */
    const day = when && (kind === "medication" || kind === "pickup") ? { care_date: when } : {};
    create.mutate({ type: kind, body: text, child_id: childId, previous_request_id: prev ?? null, ...fields, ...day, ...(pickMode ? { consult_mode: mode } : {}) }, { onSuccess: (r) => onSent(r.request.id), onError: fail });
  };

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="보내기 전에 확인">
      <h3>보내기 전에 확인해 주세요</h3>
      <dl className="kv">
        <dt>아이</dt><dd>{childName ?? "—"}</dd>
        {when && <><dt>날짜</dt><dd>{dayName(when)}</dd></>}
        <dt>종류</dt>
        <dd>
          {kind === "reply" ? "알림장 답장" : pickKind ? (
            <span className="kinds" role="group" aria-label="요청 종류">
              {KINDS.map((k) => <button key={k} type="button" className={`chip${k === kind ? " on" : ""}`} aria-pressed={k === kind} onClick={() => { setKind(k as RequestType); setPickKind(false); }}>{TYPE_LABEL[k]}</button>)}
            </span>
          ) : (
            <span className="kindline">{TYPE_LABEL[kind]}{ro(TYPE_LABEL[kind] ?? "")} 보내요<button type="button" className="lnk" onClick={() => setPickKind(true)}>바꾸기</button></span>
          )}
        </dd>
        {pickMode && <><dt>방식</dt><dd>
          <span className="qchips" role="group" aria-label="상담 방식 고르기">
            {([["in_person", "대면"], ["video", "화상"]] as const).map(([v, t]) => <button key={v} type="button" className={`chip${mode === v ? " on" : ""}`} aria-pressed={mode === v} onClick={() => setMode(v)}>{t}</button>)}
          </span>
        </dd></>}
        {CARE[kind]?.map((f) => {
          const quick = f.key === "pickup_name" ? guardians.map((g) => g.display_name) : QUICK[f.key] ?? [];
          return (
            <Fragment key={f.key}><dt>{f.label}</dt><dd>
              <input value={care[f.key] ?? ""} onChange={(e) => setCare((c) => ({ ...c, [f.key]: e.target.value, ...(f.key === "pickup_name" ? { pickup_guardian_id: undefined } : {}) }))} placeholder={f.ph} aria-label={f.label} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} />
              {f.key === "pickup_time" && (care.pickup_time?.trim() ? <TimeRead raw={care.pickup_time} /> : unread && <p className="small" style={{ margin: "4px 0 0" }}>몇 시인지 적어 주세요</p>)}
              {quick.length > 0 && (
                <span className="qchips" role="group" aria-label={`${f.label} 고르기`}>
                  {quick.map((v) => { const on = care[f.key] === v; return (
                    <button key={v} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on}
                      onClick={() => setCare((c) => ({ ...c, [f.key]: on ? "" : v, ...(f.key === "pickup_name" ? { pickup_guardian_id: on ? undefined : guardians.find((g) => g.display_name === v)?.id } : {}) }))}>{v}</button>
                  ); })}
                </span>
              )}
            </dd></Fragment>
          );
        })}
        <dt>보낼 말</dt>
        <dd><textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={2000} aria-label="선생님께 보낼 말" style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", resize: "vertical", padding: "2px 0" }} /></dd>
      </dl>
      <p className="small" style={{ margin: 0 }}>{kind === "medication" ? "선생님이 확인한 뒤 먹여요. 먹이면 완료 알림이 와요." : CARE[kind] ? "빈칸은 선생님이 다시 물어봐요." : "선생님이 확인하고 답해 드려요."}</p>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row">
        <button type="button" className="btn ghost" style={{ flex: 1 }} disabled={busy} onClick={() => onFix(body)}>고치기</button>
        <button type="button" className="btn primary" style={{ flex: 2, whiteSpace: "nowrap" }} disabled={busy || (!body.trim() && !(CARE[kind] ?? []).some((f) => String(care[f.key] ?? "").trim()))} onClick={send}>{busy ? "보내는 중" : "선생님께 보내기"}</button>
      </div>
    </section>
  );
}
