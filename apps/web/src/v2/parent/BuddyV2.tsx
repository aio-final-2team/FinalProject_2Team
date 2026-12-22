/* 학부모 v2 · 유치온 친구. 캔버스 P5(종류 고르기) · P12(보내기 전에 확인) 형태 그대로.
   공용 인계 12/22 '학부모 화면 설계 기준'을 따른다:
   - 아이와 날짜를 입력창 가까이 표시하고, 다자녀는 보내기 전에 아이를 확인한다.
   - 질문은 받은 알림장에서 짧은 근거와 원문 링크로 답한다(학부모용 AI 답변 API는 없다). 기록에 없으면 없다고 말하고 '선생님께 묻기'로 잇는다.
   - 선생님께 보낼 요청은 확인 카드로 보여 주고, 보호자가 누른 뒤 접수한다. 접수 응답이 온 뒤에만 '선생님께 전했어요'.
   - 투약 양·시간은 보호자가 쓴 그대로 보낸다(짐작하지 않음). */
import { Fragment, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { useNoteReply } from "@/api/notes";
import { TYPE_LABEL, useCreateRequest, type CareInput, type RequestType } from "@/api/requests";
import { kstDate } from "@/api/staff";
import { itemLabel, nameI, noMd, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { BUDDY, md, useChild, useNotesOn, useTodayRequests } from "./data";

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
const CARE: Partial<Record<Kind, { key: keyof CareInput; label: string; ph: string }[]>> = {
  medication: [{ key: "medication_name", label: "약", ph: "예: 감기 시럽" }, { key: "medication_dose", label: "양", ph: "약 봉투에 적힌 대로" }, { key: "medication_time", label: "시간", ph: "예: 점심 먹은 뒤" }],
  pickup: [{ key: "pickup_name", label: "오는 분", ph: "예: 김미영" }, { key: "pickup_relation", label: "관계", ph: "예: 할머니" }, { key: "pickup_time", label: "시간", ph: "예: 16:30" }],
};
/* 알림장에서 찾아 답할 질문과, 그때 볼 항목 */
const LOOKUP: { re: RegExp; keys: string[] }[] = [
  { re: /먹|간식|점심|식사|식단|밥/, keys: ["meal", "child"] },
  { re: /준비물|챙겨|가져/, keys: ["supplies"] },
  { re: /약|투약/, keys: ["medication"] },
  { re: /하원|귀가|데리러/, keys: ["pickup"] },
  { re: /어땠|오늘 하루|지냈|놀|활동|알림장/, keys: ["child", "day"] },
];
function guess(t: string): RequestType {
  if (/약|시럽|투약|해열|연고/.test(t)) return "medication";
  if (/하원|데리러|픽업|귀가/.test(t)) return "pickup";
  if (/상담|면담/.test(t)) return "consultation";
  if (/불편|속상|항의|민원|다쳤|다친/.test(t)) return "complaint";
  return "inquiry";
}

type Turn = { id: number; me?: string; them?: ReactNode; draft?: { kind: Kind; body: string } };

export default function BuddyV2() {
  const [params] = useSearchParams();
  const noteDate = params.get("note");
  const date = noteDate ?? kstDate(0);
  const { child, kids, pick } = useChild();
  const notes = useNotesOn(date);
  const note = notes.data?.find((n) => n.child_id === child?.id);
  const { open } = useTodayRequests();
  const asked = params.get("type");
  const first: Kind | null = noteDate ? "reply" : KINDS.find((k) => k === asked) ?? null;
  const [kind, setKind] = useState<Kind | null>(first);
  const [turns, setTurns] = useState<Turn[]>(() => (first && first !== "reply" ? [{ id: 0, them: ASK[first] }] : []));
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const id = useRef(1);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const name = child ? nameI(child.display_name) : "아이";

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, typing]);
  /* 아이를 바꾸면 쓰던 대화를 새 아이 대화에 섞지 않는다 */
  const switchKid = (k: string) => { if (k === child?.id) return; pick(k); setTurns([]); setKind(noteDate ? "reply" : null); setText(""); };

  const add = (t: Omit<Turn, "id">) => setTurns((x) => [...x, { ...t, id: id.current++ }]);
  const later = (t: Omit<Turn, "id">) => { setTyping(true); window.setTimeout(() => { setTyping(false); add(t); }, 480); };

  const choose = (k: Kind) => { setKind(k); setTurns((x) => x.filter((t) => !t.draft)); later({ them: ASK[k] }); window.setTimeout(() => input.current?.focus(), 50); };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    setText("");
    add({ me: q });
    if (kind) return later({ draft: { kind, body: q } });
    /* 종류를 안 골랐으면: 받은 알림장에서 먼저 찾아본다 */
    const hit = LOOKUP.find((l) => l.re.test(q));
    if (hit) return later({ them: <Grounded note={note} date={date} keys={hit.keys} name={name} loading={notes.isPending} failed={notes.isError} onAsk={() => { setKind("inquiry"); later({ draft: { kind: "inquiry", body: q } }); }} /> });
    const k = guess(q);
    setKind(k);
    later({ draft: { kind: k, body: q } });
  };

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}>
        <div className="row" style={{ gap: 8 }}>
          <div><h1 className="ttl">유치온 친구</h1><p className="sub">선생님께 전할 내용을 함께 정리해요</p></div>
        </div>
      </header>
      <main className="body" role="log" aria-live="polite" aria-label="유치온 친구와 나눈 대화" style={{ gap: 12, paddingBottom: "calc(230px + env(safe-area-inset-bottom))" }}>
        <div className="row" style={{ alignItems: "flex-start", gap: 10 }}>
          <img src={BUDDY} alt="유치온 친구" style={{ width: 48, height: 48, flex: "none" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: 12, minWidth: 0 }}>
            <p className="bubble them" style={{ maxWidth: "100%" }}>
              {noteDate
                ? <>{md(noteDate)} 알림장을 보고 계셨네요.<br />선생님께 답장을 쓰거나, 알림장 내용을 물어볼 수 있어요.</>
                : <>{child ? `${child.display_name} 보호자님, ` : ""}무엇을 도와드릴까요?<br />종류를 고르면 선생님께 정리해서 전해 드려요.</>}
            </p>
            <div className="chips" role="group" aria-label="요청 종류">
              {noteDate && <button type="button" className={`chip${kind === "reply" ? " on" : ""}`} aria-pressed={kind === "reply"} onClick={() => choose("reply")}>답장</button>}
              {KINDS.map((k) => <button key={k} type="button" className={`chip${kind === k ? " on" : ""}`} aria-pressed={kind === k} onClick={() => choose(k)}>{TYPE_LABEL[k]}</button>)}
            </div>
            {!noteDate && <p className="small" style={{ margin: 0 }}>종류를 고르지 않고 물어보면 받은 알림장에서 먼저 찾아봐요.</p>}
            {open.length > 0 && <Link className="small" to="/parent/requests" style={{ textDecoration: "none" }}>진행 중 {open.length}건은 <b style={{ color: "var(--ai)", textDecoration: "underline" }}>요청 탭</b>에서 볼 수 있어요 ›</Link>}
          </div>
        </div>

        {turns.map((t) => t.me ? <p key={t.id} className="bubble me appear">{t.me}</p> : t.draft ? (
          <Draft key={t.id} kind={t.draft.kind} body={t.draft.body} note={note} childId={child?.id} childName={child?.display_name}
            onKind={(k) => setKind(k)} onFix={(b) => { setTurns((x) => x.filter((v) => v.id !== t.id)); setText(b); input.current?.focus(); }} />
        ) : (
          <div key={t.id} className="row appear" style={{ alignItems: "flex-start", gap: 10 }}>
            <img src={BUDDY} alt="" style={{ width: 40, height: 40, flex: "none" }} />
            <div className="bubble them" style={{ maxWidth: "100%", display: "flex", flexDirection: "column", gap: 8 }}>{t.them}</div>
          </div>
        ))}
        {typing && <div className="row" style={{ alignItems: "flex-start", gap: 10 }}><img src={BUDDY} alt="" style={{ width: 40, height: 40, flex: "none" }} /><span className="bubble them dots" aria-label="입력 중"><i /><i /><i /></span></div>}
        <div ref={end} />
      </main>

      <div className="dock">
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
            <input ref={input} value={text} onChange={(e) => setText(e.target.value)} placeholder={kind ? "내용을 적어 주세요" : "궁금한 것을 물어보세요"} aria-label="유치온 친구에게 말하기" enterKeyHint="send" />
          </label>
          <button type="submit" className="btn primary" style={{ width: 44, padding: 0 }} disabled={!text.trim()} aria-label="보내기">{Ic.up}</button>
        </form>
      </div>
    </>
  );
}

/** 받은 알림장에서 찾은 답. 기록된 그대로만 보여 주고, 없으면 없다고 말한다 */
function Grounded({ note, date, keys, name, loading, failed, onAsk }: { note?: DailyNote; date: string; keys: string[]; name: string; loading: boolean; failed: boolean; onAsk: () => void }) {
  const ask = <button type="button" className="chip" style={{ alignSelf: "flex-start" }} onClick={onAsk}>선생님께 묻기</button>;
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
      <span className="small">더 궁금하면 선생님께 여쭤볼 수 있어요.</span>
      {ask}
    </>
  );
}

/** P12 '보내기 전에 확인해 주세요' */
function Draft({ kind: first, body: firstBody, note, childId, childName, onKind, onFix }: { kind: Kind; body: string; note?: DailyNote; childId?: string; childName?: string; onKind: (k: Kind) => void; onFix: (body: string) => void }) {
  const nav = useNavigate();
  const create = useCreateRequest();
  const reply = useNoteReply(note?.id);
  const [kind, setKind] = useState<Kind>(first);
  const [body, setBody] = useState(firstBody);
  const [care, setCare] = useState<CareInput>({});
  const [err, setErr] = useState("");
  const busy = create.isPending || reply.isPending;
  const fail = (e: unknown) => setErr(e instanceof ApiError && e.status === 403 ? "먼저 필수 동의가 필요해요. 전체 › 보호자 동의 내역에서 확인해 주세요." : "보내지 못했어요. 내용은 그대로 두었어요. 다시 눌러 주세요.");

  const send = () => {
    setErr("");
    if (kind === "reply") {
      if (!note) return setErr("답장할 알림장을 찾지 못했어요.");
      return reply.mutate(body.trim(), { onSuccess: (r) => nav(`/parent/requests/${r.request_id}`, { state: { sent: true } }), onError: fail });
    }
    if (!childId) return setErr("아이 정보를 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요.");
    const fields = Object.fromEntries(Object.entries(care).filter(([, v]) => String(v ?? "").trim()).map(([k, v]) => [k, String(v).trim()]));
    create.mutate({ type: kind, body: body.trim(), child_id: childId, ...fields }, { onSuccess: (r) => nav(`/parent/requests/${r.request.id}`, { state: { sent: true } }), onError: fail });
  };

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="보내기 전에 확인">
      <h3>보내기 전에 확인해 주세요</h3>
      <dl className="kv">
        <dt>아이</dt><dd>{childName ?? "—"}</dd>
        <dt>종류</dt>
        <dd>
          {kind === "reply" ? "알림장 답장" : (
            <select value={kind} onChange={(e) => { const k = e.target.value as RequestType; setKind(k); onKind(k); }} aria-label="요청 종류" style={{ font: "inherit", fontWeight: 600, border: "1px solid var(--line)", borderRadius: 10, padding: "2px 8px", background: "var(--surface)", color: "var(--ink)" }}>
              {KINDS.map((k) => <option key={k} value={k}>{TYPE_LABEL[k]}</option>)}
            </select>
          )}
        </dd>
        {CARE[kind]?.map((f) => (
          <Fragment key={f.key}><dt>{f.label}</dt><dd><input value={care[f.key] ?? ""} onChange={(e) => setCare((c) => ({ ...c, [f.key]: e.target.value }))} placeholder={f.ph} aria-label={f.label} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} /></dd></Fragment>
        ))}
        <dt>보낼 말</dt>
        <dd><textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={1000} aria-label="선생님께 보낼 말" style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", resize: "vertical", padding: "2px 0" }} /></dd>
      </dl>
      <p className="small" style={{ margin: 0 }}>{kind === "medication" ? "선생님이 확인한 뒤 먹여요. 먹이면 완료 알림이 와요." : CARE[kind] ? "빈칸은 선생님이 다시 물어봐요." : "선생님이 확인하고 답해 드려요."}</p>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row">
        <button type="button" className="btn ghost" style={{ flex: 1 }} disabled={busy} onClick={() => onFix(body)}>고치기</button>
        <button type="button" className="btn primary" style={{ flex: 1 }} disabled={busy || !body.trim()} onClick={send}>{busy ? "보내는 중" : "선생님께 보내기"}</button>
      </div>
    </section>
  );
}
