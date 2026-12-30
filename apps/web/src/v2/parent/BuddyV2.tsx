/* 학부모 v2 · 유치온 친구. 대화 안에서 보내기 전 내용을 확인한다.
   공용 인계 12/22 '학부모 화면 설계 기준'을 따른다:
   - 아이와 날짜를 입력창 가까이 표시하고, 다자녀는 보내기 전에 아이를 확인한다.
   - 질문은 AI(POST /parent/ask)가 무엇을·언제 것을 찾을지만 정하고, 내용은 기존 API의 기록 그대로 보여 준다(BuddyFound). 기록에 없으면 없다고 말하고 '선생님께 묻기'로 잇는다.
     서버의 답을 받지 못하면(인터넷 끊김·8초 넘김. 서버는 늦어도 7.2초에 답한다) 찾지 않고 연결을 확인해 달라고 한다.
     AI를 못 쓰면(동의 없음·실패) 알림장은 아래 낱말 대역으로 찾고('이번 주·어제·12월 22일' 같은 날짜는 코드가 읽는다), 전할 일의 종류는 낱말로 정하지 않고 보호자가 고른다.
   - 선생님께 보낼 요청은 확인 카드로 보여 주고, 보호자가 누른 뒤 접수한다. 접수 응답이 온 뒤에만 '선생님께 전했어요'.
   - 투약 양·시간은 보호자가 쓴 그대로 보낸다(짐작하지 않음). */
import { Fragment, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import { useNoteReply } from "@/api/notes";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { TYPE_LABEL, reqTitle, useCreateRequest, useMyRequests, useRequest, type CareInput, type RequestSummary, type RequestType } from "@/api/requests";
import { kstDate } from "@/api/staff";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { clockMinutes, findTime, kstMinutes, toHHMM } from "@/v2/live/careClock";
import { nameI, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { BUDDY, isOpen, md, useChild, useNotesOn } from "./data";
import { dayName, Found, remainingLine, type Plan, type What } from "./BuddyFound";
import { buddyChips, type BuddyChip } from "./buddyChips";
import { explicitCareRequest } from "./careIntent";
import { quoted } from "./quoted";
import { statusKind } from "./Todo";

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
/* 투약 시점은 자주 쓰는 말로 고를 수 있다. 약의 양은 약 봉투대로 직접 적는다. */
const QUICK: Partial<Record<keyof CareInput, string[]>> = {
  medication_time: ["점심 먹은 뒤", "간식 먹은 뒤", "낮잠 자기 전"],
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
const OFFER: Record<Kind, string> = {
  inquiry: "선생님께 이렇게 여쭤볼까요?",
  consultation: "상담 요청을 선생님께 보낼까요?",
  complaint: "불편했던 점을 선생님께 전할까요?",
  medication: "약 이름, 양, 먹일 시간을 확인해 주세요. 선생님이 확인한 뒤 먹여요.",
  pickup: "하원 요청으로 정리했어요. 오는 분과 시간을 확인해 주세요.",
  reply: "선생님께 이렇게 답장할까요?",
};

type Turn = { id: number; me?: string; them?: ReactNode; draft?: { kind: Kind; body: string; message?: string; date?: string | null; fill?: CareInput; question?: boolean; keep?: CareInput } };
type PendingCare = { childId?: string; kind: Kind; care: CareInput };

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
  /* 투약·귀가를 고르면 곧바로 확인 카드의 칸에 적는다. */
  const form = first != null && params.get("form") === "1";
  const careForm = !prev && (first === "medication" || first === "pickup");
  /* 끝난 요청의 '이어서 새로 말하기'(prev)는 앞 요청의 종류일 뿐 보호자가 고른 종류가 아니다. 다음 말은 AI가 무엇인지 판단한다
     (먹인 투약을 "취소해 주세요"가 새 투약 부탁으로 정리되던 것) */
  const [kind, setKind] = useState<Kind | null>(form || careForm || prev ? null : first);
  const [turns, setTurns] = useState<Turn[]>(() => (careForm ? [{ id: 1, draft: { kind: first, body: "" } }] : form && first ? [{ id: 0, them: FORM[first] ?? ASK[first] }, { id: 1, draft: { kind: first, body: "" } }] : first ? [{ id: 0, them: ASK[first] }] : []));
  const [used, setUsed] = useState<string[]>([]);
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const [thread, setThread] = useState<string | null>(null);
  const [threadAction, setThreadAction] = useState<"edit" | "cancel" | "reply" | undefined>();
  const requests = useMyRequests();
  const pending = useRef<PendingCare | null>(null);
  const id = useRef(2);
  const end = useRef<HTMLDivElement>(null);
  const said = useRef<string[]>([]); /* 이 대화에서 앞서 쓴 글(최대 3개). '그날' 같은 말을 AI가 풀 때만 쓴다 */
  const shown = useRef<{ from: string; to: string }[]>([]); /* 바로 앞 답에서 보여 준 기간. "사진은요?"처럼 이어 물으면 서버가 이 기간을 이어 쓴다 */
  const talk = useRef(0); /* 지금 대화 번호. 아이를 바꾸거나 새로 시작하면 늘어나고, 앞 대화에서 기다리던 답은 버린다(첫째 부탁이 둘째 카드로 가지 않게) */
  const input = useRef<HTMLInputElement>(null);
  const name = child ? nameI(child.display_name) : "아이";
  const suggest = buddyChips(name, !!noteDate, used);
  const current = (requests.data?.items ?? []).filter((r) => r.child_id === child?.id)
    .sort((a, b) => {
      const active = (r: RequestSummary) => statusKind(r) === "off" || statusKind(r) === "done" ? 1 : 0;
      return active(a) - active(b) || b.updated_at.localeCompare(a.updated_at);
    });
  const currentCare = careForm ? current.find((r) => r.type === first && r.care_date === kstDate(0) && statusKind(r) !== "off" && statusKind(r) !== "done") : undefined;
  const highlighted = currentCare ?? current[0];
  const openThread = (requestId: string, action?: "edit" | "cancel" | "reply") => { setThreadAction(action); setThread(requestId); };

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, typing]);
  /* 아이를 바꾸면 쓰던 대화를 새 아이 대화에 섞지 않는다 */
  const switchKid = (k: string) => { if (k === child?.id) return; talk.current++; pending.current = null; setTyping(false); pick(k); setTurns([]); setUsed([]); setKind(null); setText(""); setThread(null); setThreadAction(undefined); said.current = []; shown.current = []; };
  /* '다른 내용 새로 말하기': 보낸 요청은 요청 탭에 남기고 대화를 새로 시작한다 */
  const restart = () => { talk.current++; pending.current = null; setTyping(false); setThread(null); setThreadAction(undefined); setTurns([]); setUsed([]); setKind(null); setText(""); said.current = []; shown.current = []; };

  const add = (ts: Omit<Turn, "id">[]) => {
    const old = pending.current;
    pending.current = null;
    const next = ts.map((t) => {
      const d = t.draft;
      const same = child?.id && old?.childId === child.id && old.kind === d?.kind;
      // 새 투약 값이 하나라도 있으면 앞 약·양·시간 전체를 이어받지 않는다.
      const keep = same && !(d?.kind === "medication" && Object.values(d.fill ?? {}).some(Boolean)) ? old.care : undefined;
      return { ...t, id: id.current++, ...(d ? { draft: { ...d, keep } } : {}) };
    });
    setTurns((x) => [...x.filter((t) => !t.draft), ...next]);
  };
  const later = (ts: Omit<Turn, "id">[]) => { const now = talk.current; setTyping(true); window.setTimeout(() => { if (talk.current !== now) return; setTyping(false); add(ts); }, 480); };
  const offer = (k: Kind, body: string, message?: string) => later([{ them: OFFER[k] }, { draft: { kind: k, body, message } }]);
  /* 찾아봤는데 하나도 없을 때만 확인 카드를 띄운다(찾은 답 아래에는 늘 작은 '선생님께 묻기'가 있다) */
  const empty = (q: string) => () => add([{ them: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾지 못했어요. 선생님께 여쭤볼까요?" }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } }]);

  /** AI가 고른 계획. AI를 못 쓰면 낱말 대역으로 같은 모양을 만든다. 서버의 답을 받지 못했으면 null */
  const planFor = async (q: string): Promise<Plan | null> => {
    const recent = said.current.slice(-3);
    said.current = [...said.current, q].slice(-3);
    let ai: Plan | null = null;
    try {
      ai = await api<Plan>("/api/v1/parent/ask", { method: "POST", signal: AbortSignal.timeout(8000), body: JSON.stringify({ child_id: child!.id, text: q, recent, opened_note_date: noteDate, previous_look: shown.current }) });
    } catch (e) {
      /* 서버가 답한 오류만 아래 대역으로 */
      if (!(e instanceof ApiError)) { said.current = said.current.filter((s) => s !== q); return null; }
    }
    if (ai?.source === "ai") { shown.current = ai.look.map(({ from, to }) => ({ from, to })); return ai; }
    shown.current = [];
    if (ai?.send) return ai; // 위험 여부를 확인하지 못했으면 조회보다 사람 확인이 먼저다.
    const hit = LOOKUP.find((l) => l.re.test(q));
    const [from, to] = ruleRange(q, kstDate(0)) ?? [date, date];
    return { source: "rule", look: hit ? [{ what: hit.what, from, to }] : [], send: null, risk_level: "normal" };
  };

  const respond = (q: string, chipKind?: BuddyChip["kind"]) => {
    setTurns((x) => [...x, { id: id.current++, me: q }]);
    if (chipKind) {
      if (chipKind === "medication" || chipKind === "pickup") return later([{ draft: { kind: chipKind, body: "" } }]);
      setKind(chipKind);
      return later([{ them: ASK[chipKind] }]);
    }
    if (kind) { const k = kind; setKind(null); return offer(k, q, k === "pickup" ? "" : undefined); }
    if (!child) return later([{ them: "아이 정보를 불러오고 있어요. 잠시 뒤 다시 말해 주세요." }]);
    setTyping(true);
    const now = talk.current;
    void planFor(q).then((p) => {
      if (talk.current !== now) return;
      if (!p) {
        /* 쓴 글은 입력창에 돌려주고(그사이 새로 쓴 글이 있으면 그 글을 둔다), 열려 있던 확인 카드도 그대로 둔다 */
        setTyping(false);
        setText((t) => t || q);
        return setTurns((x) => [...x, { id: id.current++, them: "인터넷 연결을 확인하고 다시 보내 주세요." }]);
      }
      const out: Omit<Turn, "id">[] = [];
      const direct = explicitCareRequest(q);
      if (direct && !p.send && p.risk_level === "normal" && !p.remaining?.length && p.look.every((l) => l.what === direct.kind)) {
        // 분명한 한 가지 부탁인데 AI가 조회로만 읽었거나 대역으로 돌아왔을 때도 대화 안의 확인 카드로 잇는다.
        shown.current = [];
        setTyping(false);
        return add([{ them: OFFER[direct.kind] }, { draft: { kind: direct.kind, body: q, date: direct.date } }]);
      }
      const question = p.source === "ai" && !!p.send && ["medication", "pickup"].includes(p.send.type) && !!(p.look.length || p.remaining?.length);
      const send = p.send ? { kind: p.send.type as Kind, body: q, date: p.send.date, fill: p.send.care ?? undefined, question } : null;
      if ((p.risk_level === "urgent" || p.source === "rule") && send) {
        /* 다쳤다·아프다는 보여 주기보다 선생님께 먼저 전한다. AI가 답하지 못해 급한지 모를 때도 같은 말로 전한다 */
        out.push({ them: "선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요." }, { draft: send });
      } else if (p.source === "rule") {
        /* AI가 답하지 못했으면 낱말로 찾은 알림장만 보여 준다. 전할 일은 새 문장으로 다시 말하게 한다. */
        p.look.forEach((l) => out.push({ them: <Found look={l} child={child} name={name} onAsk={() => offer("inquiry", q)} /> }));
        if (noteDate) out.push({ them: OFFER.reply }, { draft: { kind: "reply", body: q } });
        else out.push({ them: "전할 일을 다 알아듣지 못했어요. 투약이나 하원 부탁이라면 내용을 다시 적어 주세요." });
      } else {
        /* 찾을 것이 여럿이면 모두 비었을 때 한 번만 확인 카드를 띄운다. 전할 일이 있으면 그 카드가 이미 있다 */
        const upcoming = (p.remaining ?? []).filter((l) => l.what === "supplies" && l.need && l.reason === "future");
        const looks = [...p.look, ...upcoming.filter((l) => !p.look.some((hit) => hit.what === "supplies" && hit.need === l.need))
          .map((l) => ({ what: l.what, from: l.need!, to: l.need!, need: l.need }))];
        const remaining = (p.remaining ?? []).filter((l) => !upcoming.includes(l));
        let left = looks.length;
        const each = send ? undefined : () => { if (--left === 0) empty(q)(); };
        looks.forEach((l) => out.push({ them: <Found look={l} child={child} name={name} onAsk={send?.question ? undefined : () => offer("inquiry", q)} onEmpty={each} /> }));
        if (remaining.length) {
          out.push({ them: <><b>더 찾을 것</b>{remaining.map((item, i) => <span key={i}>{remainingLine(item)}</span>)}</> });
        }
        if (send) out.push({ them: OFFER[send.kind] }, { draft: send });
        else if (!p.look.length && !p.remaining?.length) out.push({ them: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾을 수 없는 내용이에요. 선생님께 여쭤볼까요?" }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } });
      }
      setTyping(false);
      add(out);
    });
  };
  /* 누른 단추만 id로 숨긴다. 입력창에 직접 쓰던 글은 그대로 둔다 */
  const tap = (chip: BuddyChip) => { setUsed((u) => [...u, chip.id]); respond(chip.label, chip.kind); };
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

        {!thread && highlighted && <CurrentRequest request={highlighted} others={current.filter((r) => r.id !== highlighted.id)} onOpen={openThread} />}
        {turns.map((t) => t.me ? <p key={t.id} className="bubble me appear">{t.me}</p> : t.draft ? (careForm && currentCare ? null :
          <Draft key={t.id} kind={t.draft.kind} body={t.draft.body} message={t.draft.message} date={t.draft.date} fill={t.draft.fill} question={t.draft.question} keep={t.draft.keep} onCare={(v) => { pending.current = v; }} prev={prev} note={note} childId={child?.id} childName={child?.display_name} others={kids.filter((k) => k.id !== child?.id).map((k) => k.display_name)}
            onFix={(b) => { pending.current = null; setTurns((x) => x.filter((v) => v.id !== t.id)); setText(b); input.current?.focus(); }}
            onSent={(rid, said) => { pending.current = null; setTurns((x) => [...x.filter((v) => v.id !== t.id), ...(said ? [{ id: id.current++, me: said }] : [])]); openThread(rid); }} />
        ) : (
          <Them key={t.id} appear><div className="bubble them" style={{ display: "flex", flexDirection: "column", gap: 8 }}>{t.them}</div></Them>
        ))}
        {typing && <Them><span className="bubble them dots" aria-label="입력 중"><i /><i /><i /></span></Them>}
        {thread && <div className="teamfit thread"><RequestThread key={thread} requestId={thread} embedded onNew={restart} initialAction={threadAction} /></div>}
        <div ref={end} />
      </main>

      {!thread && <div className="dock">
        {showChips && <div className="chips scroll" role="group" aria-label={turns.length ? "이어서 물어보기" : "질문 예시"}>
          {suggest.map((chip) => <button key={chip.id} type="button" className="chip" style={{ flex: "none" }} onClick={() => tap(chip)}>{chip.label}</button>)}
        </div>}
        <div className="between" style={{ fontSize: 12.5, color: "var(--ink3)" }}>
          <span>{child ? <b style={{ color: "var(--ink2)" }}>{child.display_name}</b> : "아이"} · {md(date)}</span>
          {kids.length > 1 && (
            <span className="row" style={{ gap: 4 }}>
              {kids.map((k) => <button key={k.id} type="button" className={`chip${k.id === child?.id ? " on" : ""}`} style={{ height: 28, padding: "0 10px", fontSize: 12 }} aria-pressed={k.id === child?.id} onClick={() => switchKid(k.id)}>{k.display_name}</button>)}
            </span>
          )}
        </div>
        <div className="row" style={{ justifyContent: "center" }}>
          <button type="button" className="chip" onClick={restart}>＋ 다른 내용 새로 말하기</button>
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

/** 이미 보낸 글은 새 초안보다 먼저 보여 준다. 내용과 답장은 서버의 요청 상세를 읽는다. */
function CurrentRequest({ request, others, onOpen }: { request: RequestSummary; others: RequestSummary[]; onOpen: (id: string, action?: "edit" | "cancel" | "reply") => void }) {
  const detail = useRequest(request.id);
  const r = detail.data?.request ?? request;
  const messages = detail.data?.messages ?? [];
  const sent = messages.find((m) => m.sender_role === "parent")?.body ?? detail.data?.request.body;
  const received = [...messages].reverse().find((m) => m.sender_type !== "system" && m.sender_role !== "parent" && (m.sender_type === "agent" || m.sender_role === "teacher" || m.sender_role === "director"));
  const canEditCare = !!detail.data?.care && (r.type === "medication" || r.type === "pickup") && (r.status === "received" || r.status === "assigned");
  const canConfirm = !!detail.data && r.type === "complaint" && r.status === "sent_or_booked" && !detail.data.request.parent_confirmed_at;
  const closed = r.status === "completed" || r.status === "rejected";
  const care = detail.data?.care;
  const fields = r.type === "medication"
    ? [["약", care?.medication_name], ["양", care?.medication_dose], ["시간", care?.medication_time]]
    : r.type === "pickup" ? [["오는 분", care?.pickup_name], ["관계", care?.pickup_relation], ["시간", care?.pickup_time]] : [];
  return (
    <section className="card appear" aria-label="현재 보낸 요청" style={{ marginLeft: 50, gap: 10 }}>
      <div className="between" style={{ alignItems: "flex-start", gap: 8 }}>
        <div><p className="small" style={{ margin: 0 }}>{closed || statusKind(r) === "off" ? "최근 보낸 요청" : "현재 보낸 요청"} · {TYPE_LABEL[r.type] ?? r.type}</p><h3 style={{ margin: "3px 0 0" }}>{reqTitle(r.title) ?? "선생님께 보낸 글"}</h3></div>
        <span className="chip" style={{ flex: "none", pointerEvents: "none" }}>{r.status_label}</span>
      </div>
      {detail.isPending && <p className="small" role="status">보낸 내용과 답장을 불러오고 있어요.</p>}
      {detail.isError && <p className="small" role="alert">내용을 불러오지 못했어요. 대화를 열어 다시 확인해 주세요.</p>}
      {sent && <div><b className="small">보낸 내용</b><p style={{ whiteSpace: "pre-wrap", margin: "4px 0 0", overflowWrap: "anywhere" }}>{sent}</p></div>}
      {care && fields.length > 0 && <dl className="kv" style={{ margin: 0 }}>
        {care.care_date && <Fragment><dt>날짜</dt><dd>{md(care.care_date)}</dd></Fragment>}
        {fields.map(([label, value]) => <Fragment key={label}><dt>{label}</dt><dd>{value || "비워 둠"}</dd></Fragment>)}
      </dl>}
      {received && <div><b className="small">받은 답장 · {received.sender_role === "director" ? "원장님" : received.sender_type === "agent" ? "자동 안내" : "선생님"}</b><p style={{ whiteSpace: "pre-wrap", margin: "4px 0 0", overflowWrap: "anywhere" }}>{received.body}</p></div>}
      <div className="row" style={{ flexWrap: "wrap" }}>
        <button type="button" className="btn primary" onClick={() => onOpen(request.id)}>{received ? "답장과 대화 보기" : "보낸 요청 확인"}</button>
        {canEditCare && <><button type="button" className="btn ghost" onClick={() => onOpen(request.id, "edit")}>고치기</button><button type="button" className="btn ghost" onClick={() => onOpen(request.id, "cancel")}>취소하기</button></>}
        {canConfirm && <button type="button" className="btn ghost" onClick={() => onOpen(request.id)}>답장 확인하기</button>}
        {!closed && received && <button type="button" className="btn ghost" onClick={() => onOpen(request.id, "reply")}>답장하기</button>}
      </div>
      {others.length > 0 && <details><summary className="small" style={{ cursor: "pointer" }}>다른 보낸 요청 {others.length}건</summary>
        <div style={{ display: "grid", gap: 6, marginTop: 8 }}>{others.map((item) => <button key={item.id} type="button" className="btn ghost" style={{ justifyContent: "space-between", textAlign: "left" }} onClick={() => onOpen(item.id)}><span>{TYPE_LABEL[item.type] ?? item.type} · {reqTitle(item.title) ?? "보낸 글"}</span><span>{item.status_label}</span></button>)}</div>
      </details>}
    </section>
  );
}

/** 귀가 시간을 어떻게 읽었는지 보내기 전에 보여 준다(4:30이 새벽으로 가지 않았는지 보호자가 확인) */
function TimeRead({ raw }: { raw: string }) {
  const t = toHHMM(raw);
  if (!t) return <p className="small" style={{ margin: "4px 0 0" }}>16:30처럼 적어 주세요</p>;
  const [h, mi] = t.split(":").map(Number);
  return <p className="small" style={{ margin: "4px 0 0" }}>{h < 12 ? "오전" : "오후"} {h % 12 || 12}시{mi ? ` ${mi}분으로` : "로"} 보내요</p>;
}
/** P12 '보내기 전에 확인해 주세요' */
function Draft({ kind, body: firstBody, message, date, fill, question, keep, onCare, prev, note, childId, childName, others = [], onFix, onSent }: { kind: Kind; body: string; message?: string; date?: string | null; fill?: CareInput; question?: boolean; keep?: CareInput; onCare: (v: PendingCare) => void; prev?: string | null; note?: DailyNote; childId?: string; childName?: string; others?: string[]; onFix: (body: string) => void; onSent: (requestId: string, said?: string) => void }) {
  const create = useCreateRequest();
  const reply = useNoteReply(note?.id);
  const [body, setBody] = useState(message ?? firstBody);
  const source = body.trim() || (message === "" ? firstBody : body);
  /* 글을 고치면 처음 읽은 날을 쓰지 않는다. 서버가 고친 글에서 할 날을 다시 읽는다 */
  const edited = body.trim() !== (message ?? firstBody).trim();
  const when = edited ? null : date;
  const together = CARE[kind] ? others.filter((name) => source.includes(name)) : [];
  /* 같은 아이·같은 날 이미 보낸 투약(돌려보냄·취소 빼고). 다른 약일 수 있어 알리기만 하고 막지 않는다 */
  const reqs = useMyRequests().data?.items ?? [];
  /* 할 날을 아는 것은 고치지 않은 글에서 AI가 하루로 읽었을 때뿐이다. 날이 없거나 하루로 못 정했거나(null), 종류를 먼저 골라 읽지 않았거나, 글을 고쳤으면
     서버가 보낸 뒤 글에서 다시 읽으니 같은 날이라고 단정하지 않고 오늘 투약이 있다는 사실만 알린다(다른 날 부탁일 수 있어 고치라고 하지 않는다) */
  const known = !edited && typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : null;
  const sameDay = kind === "medication" ? reqs.filter((r) => r.type === "medication" && r.child_id === childId && r.care_date === (known ?? kstDate(0)) && statusKind(r) !== "off") : [];
  /* 보호자가 한 말에 관계·시간이 있으면 케어 칸에 미리 채운다("할머니가 4시 반쯤 데리러 가요" → 관계 할머니, 시간 16:30). 고칠 수 있다.
     귀가 시간은 서버가 받는 16:30 꼴로, 투약 시간은 자유 글이라 쓴 말 그대로("오후 2시") 넣는다 */
  /* 글에 시간 말이 있는데 다 읽지 못했으면("3시에서 4시 사이") 칸을 비워 두고 몇 시인지 묻는다 */
  const said = findTime(source);
  const unread = kind === "pickup" && said !== undefined && !(said && toHHMM(said));
  /* 미리 채운 칸은 지금 보낼 말에서 읽는다. 글을 고치면 고친 글에 그대로 없는 값은 빠지고(서버가 고친 글에서 다시 읽는다), 보호자가 칸에 직접 쓴 값은 그대로 둔다 */
  const [typed, setTyped] = useState<CareInput>({});
  const care: CareInput = useMemo(() => {
    /* AI 계획이 글에서 글자 그대로 옮긴 약·양·오는 분(fill). 보내면 선생님이 받는 값과 같다. AI를 못 썼으면 아래 대역만 */
    const c: CareInput = Object.fromEntries(Object.entries(fill ?? {}).filter(([, v]) => v && quoted(v, source))) as CareInput;
    if (kind === "pickup") {
      /* 낱말 대역은 AI가 읽지 못했을 때만. "엄마 친구가"를 엄마로 채우면 등록된 분으로 넘어가서, 오는 분으로 바로 쓴 말("엄마가")이 하나일 때만 채운다 */
      const rel = fill ? [] : ["할머니", "할아버지", "엄마", "아빠", "이모", "고모", "삼촌"].filter((w) => source.trim() === w || new RegExp(`(^|\\s)${w}(가|이|께서)`).test(source));
      if (rel.length === 1) c.pickup_relation = rel[0];
      const t = said ? toHHMM(said) : null;
      if (t) c.pickup_time = t;
    }
    if (kind === "medication" && said && !c.medication_time) c.medication_time = said;
    /* 앞 카드 값은 새 글과 섞여도 되는 것만 잇는다. 사람이 바뀌면 앞사람의 이름·관계·등록 번호를, 시간을 다시 말했으면 앞 시간을, 새 약 값이 있으면 앞 약을 모두 뺀다 */
    const old: CareInput = kind === "medication" && Object.values(c).some(Boolean) ? {} : { ...keep };
    if (c.pickup_name || c.pickup_relation) { delete old.pickup_name; delete old.pickup_relation; delete old.pickup_guardian_id; }
    if (unread) delete old.pickup_time;
    return { ...old, ...c, ...typed };
  }, [source, fill, kind, keep, said, typed, unread]);
  useEffect(() => { onCare({ childId, kind, care }); }, [childId, kind, care, onCare]);
  /* 누르거나 쓴 칸은 미리 채운 값과 같아도 보호자가 정한 값으로 남긴다. 오는 분의 이름과 등록 번호는 늘 같이 바뀐다(이름은 비고 번호만 숨어서 가지 않게) */
  const setCare = (v: CareInput) => setTyped((t) => ({ ...t, ...v }));
  /* 상담 방식: 선택 기능(화상)이 켜져 있을 때만 고르고, 보호자가 누른 방식만 보낸다. 글에서 짐작해 미리 고르지 않는다 */
  const [mode, setMode] = useState<"in_person" | "video" | null>(null);
  const pickMode = kind === "consultation" && SHOW_OPTIONAL_FEATURES;
  const [pastOk, setPastOk] = useState<string | null>(null);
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
      if (!t) return setErr("하원 시간은 16:30처럼 적어 주세요.");
      fields.pickup_time = t;
      /* 오늘 일인데 벌써 지난 시각이면 한 번 되묻는다(11:48에 "10시에 데리러 갈게요"가 그대로 접수됐다). 한 번 더 누르면 그대로 보낸다.
         글을 고쳤으면(when이 비면) 서버가 할 날을 다시 읽어 오늘일 수 있으니 같이 묻는다 */
      const past = (!when || when === kstDate(0)) && (clockMinutes(t) ?? 24 * 60) < kstMinutes();
      if (past && pastOk !== t) { setPastOk(t); return setErr(`${edited ? "오늘이면 " : ""}${t}은 벌써 지난 시각이에요. 맞으면 한 번 더 눌러 주세요. 아니면 시간을 고쳐 주세요.`); }
    }
    /* 칸만 채우고 보낼 말을 비워 두면 칸 내용으로 보낼 말을 만든다 */
    const text = body.trim() || (CARE[kind] ?? []).map((f) => fields[f.key]).filter(Boolean).join(" · ");
    if (!text) return setErr(kind === "medication" ? "약 이름이나 보낼 말을 적어 주세요." : "오는 분이나 보낼 말을 적어 주세요.");
    /* 투약·귀가는 그날(care_date)을 같이 보낸다. 다른 종류에는 서버가 받지 않는 칸이다 */
    const day = when && (kind === "medication" || kind === "pickup") ? { care_date: when } : {};
    create.mutate({ type: kind, body: text, child_id: childId, previous_request_id: prev ?? null, ...fields, ...day, ...(pickMode && mode ? { consult_mode: mode } : {}) }, { onSuccess: (r) => onSent(r.request.id), onError: fail });
  };

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="보내기 전에 확인">
      <h3>보내기 전에 확인해 주세요</h3>
      <dl className="kv">
        <dt>아이</dt><dd>{childName ?? "—"}
          {/* 서버가 글을 읽어 같은 부탁인 형제에게도 따로 만든다. 카드에 한 아이만 보여 다른 아이가 빠진 줄 알지 않게 알린다 */}
          {together.length > 0 && <p className="small" style={{ margin: "4px 0 0" }}>{together.join(", ")}도 같은 부탁이면 따로 만들어 함께 보내요</p>}
        </dd>
        {when ? <><dt>날짜</dt><dd>{dayName(when)}</dd></>
          /* 글에서 할 날을 하나로 못 읽은 투약·귀가는 서버가 보낸 날 일로 받는다. 보내기 전에 보호자가 알고 고칠 수 있게 알린다 */
          : CARE[kind] && <><dt>날짜</dt><dd>{edited ? "고친 글에서 다시 읽어요" : dayName(kstDate(0))}
            <p className="small" style={{ margin: "4px 0 0" }}>글에 다른 날이 없으면 오늘 일로 전해요. 다른 날이면 보낼 말에 “1월 4일”처럼 날짜를 적어 주세요.</p></dd></>}
        {pickMode && <><dt>방식</dt><dd>
          <span className="qchips" role="group" aria-label="상담 방식 고르기">
            {([["in_person", "대면"], ["video", "화상"]] as const).map(([v, t]) => <button key={v} type="button" className={`chip${mode === v ? " on" : ""}`} aria-pressed={mode === v} onClick={() => setMode(v)}>{t}</button>)}
          </span>
          {!mode && <p className="small" style={{ margin: "4px 0 0" }}>고르지 않으면 대면으로 신청해요</p>}
        </dd></>}
        {CARE[kind]?.map((f) => {
          const quick = QUICK[f.key] ?? [];
          const clear: CareInput = f.key === "pickup_name" ? { pickup_name: "", pickup_guardian_id: undefined } : { [f.key]: "" };
          return (
            <Fragment key={f.key}><dt>{f.label}</dt><dd>
              <input value={care[f.key] ?? ""} onChange={(e) => setCare({ ...clear, [f.key]: e.target.value })} placeholder={f.ph} aria-label={f.label} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} />
              {f.key === "pickup_time" && (care.pickup_time?.trim() ? <TimeRead raw={care.pickup_time} /> : unread && <p className="small" style={{ margin: "4px 0 0" }}>몇 시인지 적어 주세요</p>)}
              {quick.length > 0 && (
                <span className="qchips" role="group" aria-label={`${f.label} 고르기`}>
                  {quick.map((value) => (
                    <button key={value} type="button" className={`chip${care[f.key] === value ? " on" : ""}`} aria-pressed={care[f.key] === value} onClick={() => setCare(care[f.key] === value ? clear : { [f.key]: value })}>{value}</button>
                  ))}
                </span>
              )}
            </dd></Fragment>
          );
        })}
        {question && !edited && CARE[kind] && <><dt>질문</dt><dd>글에 적은 질문은 문의로 따로 남겨요</dd></>}
        <dt>보낼 말</dt>
        <dd><textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={2000} aria-label="선생님께 보낼 말" style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", resize: "vertical", padding: "2px 0" }} /></dd>
      </dl>
      <p className="small" style={{ margin: 0 }}>{kind === "medication" ? "선생님이 확인한 뒤 먹여요. 먹이면 완료 알림이 와요." : CARE[kind] ? "빈칸은 선생님이 다시 물어봐요." : "선생님이 확인하고 답해 드려요."}</p>
      {/* 보내는 동안에는 방금 보낸 이 요청이 목록에 들어와도 "이미 보냈어요"라고 하지 않는다 */}
      {!busy && sameDay.length > 0 && <p className="small" role="status" style={{ margin: 0 }}>{known ? `같은 날 투약 요청을 이미 보냈어요.${sameDay.some(isOpen) ? " 바꾸려면 보낸 요청에서 고쳐 주세요." : ""}` : "오늘 투약 요청이 이미 있어요."}</p>}
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row">
        <button type="button" className="btn ghost" style={{ flex: 1 }} disabled={busy} onClick={() => onFix(body || firstBody)}>고치기</button>
        <button type="button" className="btn primary" style={{ flex: 2, whiteSpace: "nowrap" }} disabled={busy || (!body.trim() && !(CARE[kind] ?? []).some((f) => String(care[f.key] ?? "").trim()))} onClick={send}>{busy ? "보내는 중" : "선생님께 보내기"}</button>
      </div>
    </section>
  );
}
