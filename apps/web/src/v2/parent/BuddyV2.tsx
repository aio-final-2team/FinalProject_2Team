/* 학부모 v2 · 유치온 친구. 캔버스 P5(종류 고르기) · P12(보내기 전에 확인) 형태 그대로.
   공용 인계 12/22 '학부모 화면 설계 기준'을 따른다:
   - 아이와 날짜를 입력창 가까이 표시하고, 다자녀는 보내기 전에 아이를 확인한다.
   - 질문은 받은 알림장에서 짧은 근거와 원문 링크로 답한다(학부모용 AI 답변 API는 없다). 기록에 없으면 없다고 말하고 '선생님께 묻기'로 잇는다.
   - 선생님께 보낼 요청은 확인 카드로 보여 주고, 보호자가 누른 뒤 접수한다. 접수 응답이 온 뒤에만 '선생님께 전했어요'.
   - 투약 양·시간은 보호자가 쓴 그대로 보낸다(짐작하지 않음). */
import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { useNoteReply } from "@/api/notes";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { TYPE_LABEL, useCreateRequest, usePickupGuardians, type CareInput, type RequestType } from "@/api/requests";
import { kstDate } from "@/api/staff";
import { itemLabel, nameI, noMd, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { BUDDY, md, useChild, useNotesOn } from "./data";

type Kind = RequestType | "reply";
const KINDS: RequestType[] = ["inquiry", "consultation", "complaint", "medication", "pickup"];
const ASK: Record<Kind, string> = {
  inquiry: "궁금한 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  consultation: "상담하고 싶은 내용과 편한 때를 적어 주세요. 선생님이 시간을 골라 보내 드려요.",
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
/* 알림장에서 찾아 답할 질문과, 그때 볼 항목 */
const LOOKUP: { re: RegExp; keys: string[] }[] = [
  { re: /먹|간식|점심|식사|식단|밥/, keys: ["meal", "child"] },
  { re: /준비물|챙겨|가져/, keys: ["supplies"] },
  { re: /투약|약 먹|약은/, keys: ["medication"] },
  { re: /하원했|귀가했/, keys: ["pickup"] },
  { re: /어땠|오늘 하루|지내|지냈|친구|놀|활동|알림장/, keys: ["child", "day"] },
];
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

type Turn = { id: number; me?: string; them?: ReactNode; draft?: { kind: Kind; body: string } };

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
  const input = useRef<HTMLInputElement>(null);
  const name = child ? nameI(child.display_name) : "아이";
  const suggest = (noteDate ? ["선생님께 답장 쓸게요", `오늘 ${name}는 어땠어?`, "오늘 뭐 먹었어?", "내일 준비물이 뭐야?"] : [`오늘 ${name}는 어땠어?`, "오늘 뭐 먹었어?", "내일 준비물이 뭐야?", "선생님과 상담하고 싶어", "약을 보내려고 해요", "하원 때 다른 분이 가요"]).filter((q) => !used.includes(q));

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, typing]);
  /* 아이를 바꾸면 쓰던 대화를 새 아이 대화에 섞지 않는다 */
  const switchKid = (k: string) => { if (k === child?.id) return; pick(k); setTurns([]); setUsed([]); setKind(null); setText(""); setThread(null); };
  /* '다른 내용 새로 말하기': 보낸 요청은 요청 탭에 남기고 대화를 새로 시작한다 */
  const restart = () => { setThread(null); setTurns([]); setUsed([]); setKind(null); setText(""); };

  const add = (ts: Omit<Turn, "id">[]) => setTurns((x) => [...x.filter((t) => !t.draft), ...ts.map((t) => ({ ...t, id: id.current++ }))]);
  const later = (ts: Omit<Turn, "id">[]) => { setTyping(true); window.setTimeout(() => { setTyping(false); add(ts); }, 480); };
  const offer = (k: Kind, body: string) => later([{ them: OFFER[k] }, { draft: { kind: k, body } }]);

  const respond = (q: string) => {
    setTurns((x) => [...x, { id: id.current++, me: q }]);
    if (q === "선생님께 답장 쓸게요") { setKind("reply"); return later([{ them: ASK.reply }]); }
    if (kind) { const k = kind; setKind(null); return offer(k, q); }
    const hit = LOOKUP.find((l) => l.re.test(q));
    const want = intent(q);
    const out: Omit<Turn, "id">[] = [];
    /* 알림장에 답이 있는지 미리 본다. 없으면 '선생님께 묻기'를 한 번 더 누르지 않게 바로 확인 카드를 띄운다(12/22 A안) */
    const answerable = !!hit && !!note && hit.keys.some((k) => note.content.items.some((i) => i.key === k && i.value?.trim()));
    const direct = !!hit && !want && !notes.isPending && !answerable;
    if (hit) out.push({ them: <Grounded note={note} date={date} keys={hit.keys} name={name} loading={notes.isPending} failed={notes.isError} quiet={!!want || direct} onAsk={() => offer("inquiry", q)} /> });
    if (direct) out.push({ draft: { kind: noteDate ? "reply" : "inquiry", body: q } });
    if (want) {
      if (/^(선생님과 )?상담하고 싶어$|^약을 보내려고 해요$|^하원 때 다른 분이 가요$/.test(q)) { setKind(want); out.push({ them: ASK[want] }); }
      else out.push({ them: OFFER[want] }, { draft: { kind: want, body: q } });
    } else if (!hit) {
      out.push({ them: noteDate ? OFFER.reply : "받은 알림장에서는 찾을 수 없는 내용이에요. 선생님께 여쭤볼까요?" }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } });
    }
    later(out);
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
          <Draft key={t.id} kind={t.draft.kind} body={t.draft.body} prev={t.draft.kind === first ? prev : null} note={note} childId={child?.id} childName={child?.display_name}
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
          <button type="submit" className="btn primary" style={{ width: 44, padding: 0 }} disabled={!text.trim()} aria-label="보내기">{Ic.up}</button>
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

/** 받은 알림장에서 찾은 답. 기록된 그대로만 보여 주고, 없으면 없다고 말한다 */
function Grounded({ note, date, keys, name, loading, failed, quiet, onAsk }: { note?: DailyNote; date: string; keys: string[]; name: string; loading: boolean; failed: boolean; quiet?: boolean; onAsk: () => void }) {
  const ask = quiet ? null : <button type="button" className="chip" style={{ alignSelf: "flex-start" }} onClick={onAsk}>선생님께 묻기</button>;
  if (failed) return <>알림장을 불러오지 못해 확인하지 못했어요. 잠시 뒤 다시 물어봐 주세요.{ask}</>;
  if (loading) return <>알림장을 불러오고 있어요. 잠시 뒤 다시 물어봐 주세요.</>;
  if (!note) return <>{md(date)} {name}의 알림장이 아직 오지 않아 확인되지 않아요. 선생님께 여쭤볼까요?{ask}</>;
  const found = keys.map((k) => note.content.items.find((i) => i.key === k && i.value?.trim())).filter(Boolean) as DailyNote["content"]["items"];
  if (!found.length) return <>{md(date)} 알림장에는 이 내용이 적혀 있지 않아요. 선생님께 여쭤볼까요?{ask}</>;
  return (
    <>
      {md(date)} 알림장에 이렇게 적혀 있어요.
      {found.map((i, k) => (
        <Link key={k} className="src" to={`/parent/notes/${note.note_date}`}>
          <b>알림장 · {i.key === "child" ? `${name} 이야기` : i.key === "day" ? "오늘 반 활동" : i.key === "meal" ? "오늘 식단" : itemLabel(i)}</b>{noMd(i.value)}
        </Link>
      ))}
      {ask}
    </>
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
/** 귀가 시간 글을 서버가 받는 HH:MM으로. 앞에서부터 시간만 읽고 뒤의 '쯤·에·까지·데리러 가요'는 버린다.
 *  오전·오후가 없으면 한 자리로 쓴 1~7시는 하원 시간이라 오후로 본다("4:30"·"4시 반" → 16:30, "07:30"은 그대로) */
function toHHMM(raw: string): string | null {
  let s = raw.replace(/\s+/g, "").toLowerCase();
  s = s.replace(/^(오전|오후)?(열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)시/, (_, ap = "", k: string) => `${ap}${KO_HOUR[k]}시`);
  let h: number, mi: number, ap: string | undefined, one = false;
  let m = s.match(/^(오전|오후)?(\d{1,2})[:：.](\d{2})(am|pm)?/);
  if (m) { ap = m[1] ?? (m[4] === "pm" ? "오후" : m[4] === "am" ? "오전" : undefined); h = +m[2]; mi = +m[3]; one = m[2].length === 1; }
  else if ((m = s.match(/^(\d{2})(\d{2})$/))) { h = +m[1]; mi = +m[2]; }
  else if ((m = s.match(/^(오전|오후)?(\d{1,2})시(반|(\d{1,2})분)?/))) { ap = m[1]; h = +m[2]; mi = m[3] === "반" ? 30 : m[4] ? +m[4] : 0; one = h <= 9; }
  else return null;
  if (ap === "오후" && h < 12) h += 12;
  else if (ap === "오전" && h === 12) h = 0;
  else if (!ap && one && h >= 1 && h <= 7) h += 12;
  if (h > 23 || mi > 59) return null;
  return `${String(h).padStart(2, "0")}:${String(mi).padStart(2, "0")}`;
}

/** 보호자 글 안에서 시간 부분만 찾는다("할머니가 4시 반쯤 데리러 가요" → "4시 반"). 약 양(2.5ml)은 시간으로 보지 않는다 */
function findTime(text: string): string | null {
  const m = text.match(/(오전|오후)?\s*(\d{1,2}|열한|열두|다섯|여섯|일곱|여덟|아홉|한|두|세|네|열)\s*(시(?!간)(\s*(반|\d{1,2}\s*분))?|[:：.]\d{2}(?!\s*(ml|mL|ML|밀리|㎖)))(\s*(am|pm))?/i);
  return m ? m[0].trim() : null;
}

/** P12 '보내기 전에 확인해 주세요' */
function Draft({ kind: first, body: firstBody, prev, note, childId, childName, onFix, onSent }: { kind: Kind; body: string; prev?: string | null; note?: DailyNote; childId?: string; childName?: string; onFix: (body: string) => void; onSent: (requestId: string, said?: string) => void }) {
  const create = useCreateRequest();
  const reply = useNoteReply(note?.id);
  const [kind, setKind] = useState<Kind>(first);
  const [body, setBody] = useState(firstBody);
  /* 보호자가 한 말에 관계·시간이 있으면 케어 칸에 미리 채운다("할머니가 4시 반쯤 데리러 가요" → 관계 할머니, 시간 16:30). 고칠 수 있다.
     귀가 시간은 서버가 받는 16:30 꼴로, 투약 시간은 자유 글이라 쓴 말 그대로("오후 2시") 넣는다 */
  const [care, setCare] = useState<CareInput>(() => {
    const c: CareInput = {};
    const said = findTime(firstBody);
    if (first === "pickup") {
      const rel = ["할머니", "할아버지", "엄마", "아빠", "이모", "고모", "삼촌"].find((w) => firstBody.includes(w));
      if (rel) c.pickup_relation = rel;
      const t = said ? toHHMM(said) : null;
      if (t) c.pickup_time = t;
    }
    if (first === "medication" && said) c.medication_time = said;
    return c;
  });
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
    create.mutate({ type: kind, body: text, child_id: childId, previous_request_id: prev ?? null, ...fields }, { onSuccess: (r) => onSent(r.request.id), onError: fail });
  };

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="보내기 전에 확인">
      <h3>보내기 전에 확인해 주세요</h3>
      <dl className="kv">
        <dt>아이</dt><dd>{childName ?? "—"}</dd>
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
        {CARE[kind]?.map((f) => {
          const quick = f.key === "pickup_name" ? guardians.map((g) => g.display_name) : QUICK[f.key] ?? [];
          return (
            <Fragment key={f.key}><dt>{f.label}</dt><dd>
              <input value={care[f.key] ?? ""} onChange={(e) => setCare((c) => ({ ...c, [f.key]: e.target.value, ...(f.key === "pickup_name" ? { pickup_guardian_id: undefined } : {}) }))} placeholder={f.ph} aria-label={f.label} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} />
              {f.key === "pickup_time" && care.pickup_time?.trim() && <TimeRead raw={care.pickup_time} />}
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
