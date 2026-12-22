/* 학부모 v2 · 내 요청(P6)과 요청 상세(P13). 캔버스 형태 그대로.
   상세: 단계 → 보낸 내용 → (상담) 시간 고르기 → 선생님과 주고받은 말 → 처리 기록 → 아래 고정(이어 말하기·취소). */
import { useState, type FormEvent } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { slotLabel, TYPE_LABEL, useCancelRequest, useChooseSlots, useConfirmRequest, usePatchCare, usePostMessage, useRequest, type RequestDetail, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import { noMd } from "@/domain/notes";
import { term } from "@/domain/wording";
import { slotShort } from "@/features/parent/ConsultSlots";
import { BackTop, Ic, Top } from "./ParentV2Layout";
import { isOpen, useTodayRequests, when } from "./data";

const TYPE_IC: Record<string, keyof typeof Ic> = { inquiry: "tInquiry", consultation: "tConsult", complaint: "tComplaint", medication: "tMed", pickup: "tPickup" };
/* 12/22 성주: 투약·귀가는 요청 탭에서 빼고 홈 '오늘 확인할 일'에서 본다(고치기·취소는 그 칸을 눌러 상세에서) */
const TYPES = ["inquiry", "consultation", "complaint"] as const;
const CARE = new Set(["medication", "pickup"]);

export function RequestsV2() {
  const { reqs, items: mixed } = useTodayRequests();
  const all = mixed.filter((r) => !CARE.has(r.type));
  const [more, setMore] = useState(false);
  const [type, setType] = useState<string>("all");
  const kinds = TYPES.filter((t) => all.some((r) => r.type === t));
  const items = type === "all" ? all : all.filter((r) => r.type === type);
  const open = items.filter(isOpen);
  const today = items.filter((r) => !isOpen(r) && kstDay(r.updated_at) === kstDate(0));
  const past = items.filter((r) => !isOpen(r) && kstDay(r.updated_at) !== kstDate(0));
  const list = (rs: RequestSummary[]) => <div className="card rlist">{rs.map((r) => <ReqRow key={r.id} r={r} />)}</div>;
  return (
    <>
      <Top title="내 요청" sub="선생님께 보낸 요청과 진행 상황" />
      <main className="body">
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          <div className="card"><h3>요청을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></div>
        ) : all.length === 0 ? (
          <div className="card"><h3>아직 보낸 요청이 없어요</h3><p className="muted">상담·문의·민원은 유치온 친구에게 말하면 선생님께 정리해 전해요.</p></div>
        ) : (
          <>
            {kinds.length > 1 && (
              <div className="chips scroll" role="group" aria-label="요청 종류">
                {[{ k: "all", l: "전체" }, ...kinds.map((k) => ({ k, l: TYPE_LABEL[k] }))].map(({ k, l }) => <button key={k} type="button" className={`chip${type === k ? " on" : ""}`} aria-pressed={type === k} onClick={() => setType(k)}>{l}</button>)}
              </div>
            )}
            {open.length > 0 && <section className="grp"><p className="sec">진행 중 {open.length}</p>{list(open)}</section>}
            {today.length > 0 && <section className="grp"><p className="sec">오늘 끝난 것</p>{list(today)}</section>}
            {past.length > 0 && (more ? (
              <section className="grp"><p className="sec">지난 요청</p>{list(past)}</section>
            ) : (
              <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 요청 {past.length}건</span>{Ic.chev}</button>
            ))}
            {items.length === 0 && <p className="small" style={{ textAlign: "center" }}>이 종류의 요청은 없어요.</p>}
          </>
        )}
      </main>
    </>
  );
}

/** 한 줄 요청: 종류 아이콘 · 상태(할 일이면 블루) · 제목 · 시간 */
function ReqRow({ r }: { r: RequestSummary }) {
  const act = !!r.next_action && isOpen(r);
  const done = r.status === "completed";
  return (
    <Link className="rrow" to={`/parent/requests/${r.id}`}>
      <span className={`ric t-${r.type}`} aria-hidden="true">{Ic[TYPE_IC[r.type] ?? "tInquiry"]}</span>
      <span className="rmain">
        <span className="rst"><span className={act ? "act" : done ? "done" : ""}>{term(act ? r.next_action! : r.status_label)}</span> · {when(r.updated_at)}</span>
        <b>{r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`}</b>
      </span>
      {Ic.chev}
    </Link>
  );
}

const CARE_KV: Record<string, [string, string][]> = {
  medication: [["medication_name", "약"], ["medication_dose", "양"], ["medication_time", "시간"]],
  pickup: [["pickup_name", "오는 분"], ["pickup_relation", "관계"], ["pickup_time", "시간"]],
};

export function RequestDetailV2() {
  const { requestId = "" } = useParams();
  const [search] = useSearchParams();
  const fromCareHistory = search.get("from") === "care-history";
  const sent = (useLocation().state as { sent?: boolean } | null)?.sent;
  const q = useRequest(requestId, true);
  const post = usePostMessage(requestId);
  const cancel = useCancelRequest(requestId);
  const confirm = useConfirmRequest(requestId);
  const [text, setText] = useState("");
  const [asking, setAsking] = useState(false);
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState(false);
  const [logOpen, setLogOpen] = useState(false);
  const d = q.data;
  const r = d?.request;
  const open = !!r && isOpen(r);
  const done = r?.status === "completed";
  const isCare = r?.type === "medication" || r?.type === "pickup";
  const canCancel = isCare && (r?.status === "received" || r?.status === "assigned");
  const canConfirm = r?.type === "complaint" && r.status === "sent_or_booked" && !r.parent_confirmed_at;
  const answered = (d?.messages ?? []).some((m) => m.sender_type !== "user" || (m.sender_role && m.sender_role !== "parent"));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const v = text.trim();
    if (!v) return;
    setErr("");
    post.mutate(v, { onSuccess: () => setText(""), onError: () => setErr("보내지 못했어요. 쓴 내용은 그대로 두었어요.") });
  };

  return (
    <>
      <BackTop to={r && CARE.has(r.type) ? (fromCareHistory ? "/parent/all/care-history" : "/parent/home") : "/parent/requests"} label={r && CARE.has(r.type) ? (fromCareHistory ? "투약·귀가 기록" : "홈") : "내 요청"} title={r ? ((!r.title || (r.body && noMd(r.body).trim() === r.title.trim())) ? TYPE_LABEL[r.type] ?? "요청" : r.title!) : "요청"} sub={r ? `${(!r.title || (r.body && noMd(r.body).trim() === r.title.trim())) ? "" : `${TYPE_LABEL[r.type] ?? "요청"} · `}${when(r.created_at)}에 보냈어요` : undefined} />
      <main className="body" style={{ paddingBottom: open ? "calc(200px + env(safe-area-inset-bottom))" : undefined }}>
        {q.isPending ? <div className="skel" /> : q.isError || !r ? (
          <div className="card"><h3>요청을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => q.refetch()}>다시 불러오기</button></div>
        ) : (
          <>
            {sent && <p className="pill ok" role="status" style={{ alignSelf: "flex-start" }}>{Ic.check}선생님께 전했어요</p>}
            {!(r.type === "consultation" && d?.consultation) && <div className="step" style={{ gridTemplateColumns: "repeat(3,minmax(0,1fr))" }}>
              <span className="done">보냄</span>
              <span className={done || answered ? "done" : "cur"}>{done || !open ? "선생님 확인" : term(r.status_label)}</span>
              <span className={done ? "done" : !open ? "cur" : ""}>{done ? "완료" : !open ? term(r.status_label) : "완료"}</span>
            </div>}

            {isCare && d?.care && (
              <section className="card">
                <h3>{r.type === "medication" ? "투약 내용" : "귀가 내용"}</h3>
                {!editing && <dl className="kv">{CARE_KV[r.type].map(([k, l]) => (d.care as Record<string, unknown>)[k] ? [<dt key={k + "t"}>{l}</dt>, <dd key={k}>{String((d.care as Record<string, unknown>)[k])}</dd>] : null)}</dl>}
                {d.care.missing_fields?.length ? <p className="small" style={{ margin: 0 }}>빈칸은 선생님이 다시 물어봐요.</p> : null}
                {editing && <CareEdit requestId={requestId} type={r.type} care={d.care} onDone={() => setEditing(false)} />}
              </section>
            )}

            {r.type === "consultation" && d?.consultation && <Consult requestId={requestId} status={r.status} c={d.consultation} />}

            <p className="sec">선생님과 나눈 말</p>
            {(() => {
              const first = r.body ? noMd(r.body) : r.title ?? "";
              const msgs = (d?.messages ?? []).filter((m, k) => !(k === 0 && noMd(m.body) === first));
              return (
                <>
                  {first && <Bubble mine text={first} at={r.created_at} />}
                  {msgs.map((m) => {
                    const mine = m.sender_type === "user" && (!m.sender_role || m.sender_role === "parent");
                    const who = m.sender_role === "teacher" ? "선생님" : m.sender_role === "director" ? "원장님" : "유치온 안내";
                    return <Bubble key={m.id} mine={mine} who={mine ? undefined : who} text={noMd(m.body)} at={m.created_at} />;
                  })}
                  {!msgs.some((m) => m.sender_role === "teacher" || m.sender_role === "director") && open && <p className="small" style={{ margin: "0 4px", textAlign: "center" }}>선생님이 확인하면 여기에 답이 와요.</p>}
                </>
              );
            })()}
            {canConfirm && (
              <button type="button" className="btn primary wide" disabled={confirm.isPending} onClick={() => confirm.mutate()}>{confirm.isPending ? "보내는 중" : "답변 확인했어요"}</button>
            )}

            {(d?.timeline.length ?? 0) > 0 && (
              <div className="tlog">
                <button type="button" className="tlog-tg" aria-expanded={logOpen} onClick={() => setLogOpen((v) => !v)}>
                  처리 기록 {d!.timeline.length}건 {logOpen ? "접기" : "보기"}<span className={logOpen ? "up" : ""}>{Ic.chev}</span>
                </button>
                {logOpen && (
                  <ol className="tlog-list">
                    {d!.timeline.map((t, k) => <li key={k}><span>{term(t.label)}</span><time>{when(t.at)}</time></li>)}
                    {open && <li className="next"><span>완료</span><time>끝나면 알림이 와요</time></li>}
                  </ol>
                )}
              </div>
            )}
          </>
        )}
      </main>
      {open && (
        <div className="dock">
          {asking ? (
            <>
              <p className="why">취소하면 선생님께 취소했다고 알려요.</p>
              <div className="row"><button type="button" className="btn ghost" style={{ flex: 1 }} onClick={() => setAsking(false)}>그대로 두기</button><button type="button" className="btn dark" style={{ flex: 1 }} disabled={cancel.isPending} onClick={() => cancel.mutate(undefined, { onSuccess: () => setAsking(false), onError: (e) => { setAsking(false); setErr(e instanceof ApiError && e.status === 409 ? "선생님이 이미 처리해서 취소할 수 없어요." : "취소하지 못했어요. 다시 눌러 주세요."); } })}>{cancel.isPending ? "취소하는 중" : "취소할게요"}</button></div>
            </>
          ) : (
            <>
              {canCancel && !editing && (
                <>
                  <p className="why">{r?.type === "medication" ? "먹이기 전까지 고치거나 취소할 수 있어요" : "인계 전까지 고치거나 취소할 수 있어요"}</p>
                  <div className="row"><button type="button" className="btn ghost" style={{ flex: 1 }} onClick={() => setAsking(true)}>취소 요청</button><button type="button" className="btn dark" style={{ flex: 1 }} onClick={() => setEditing(true)}>고치기</button></div>
                </>
              )}
              {err && <p className="err" role="alert">{err}</p>}
              <form className="row" style={{ gap: 8 }} onSubmit={submit}>
                <label className="field" style={{ flex: 1, minHeight: 44, display: "flex", alignItems: "center", padding: "0 14px", background: "var(--surface)" }}>
                  <input value={text} onChange={(e) => setText(e.target.value)} placeholder="선생님께 더 하실 말씀" aria-label="선생님께 이어 말하기" />
                </label>
                <button type="submit" className="btn primary" style={{ width: 44, padding: 0 }} disabled={!text.trim() || post.isPending} aria-label="보내기">{Ic.up}</button>
              </form>
            </>
          )}
        </div>
      )}
    </>
  );
}

/** P13 고치기: 투약·귀가 칸을 고쳐 다시 보낸다(선생님이 다시 확인) */
function CareEdit({ requestId, type, care, onDone }: { requestId: string; type: string; care: NonNullable<RequestDetail["care"]>; onDone: () => void }) {
  const patch = usePatchCare(requestId);
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries(CARE_KV[type].map(([k]) => [k, String((care as Record<string, unknown>)[k] ?? "")])));
  const [err, setErr] = useState("");
  const save = () => {
    const changed = Object.fromEntries(Object.entries(v).filter(([k, x]) => x.trim() !== String((care as Record<string, unknown>)[k] ?? "")).map(([k, x]) => [k, x.trim() || null]));
    if (!Object.keys(changed).length) return onDone();
    patch.mutate({ version: care.version, ...changed }, { onSuccess: onDone, onError: (e) => setErr(e instanceof ApiError && e.status === 409 ? "방금 선생님이 상태를 바꿨어요. 최신 내용을 보고 다시 고쳐 주세요." : "고치지 못했어요. 다시 눌러 주세요.") });
  };
  return (
    <>
      <dl className="kv">
        {CARE_KV[type].map(([k, l]) => [<dt key={k + "t"}>{l}</dt>, <dd key={k}><input value={v[k]} onChange={(e) => setV((x) => ({ ...x, [k]: e.target.value }))} aria-label={l} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} /></dd>])}
      </dl>
      <p className="small" style={{ margin: 0 }}>고치면 선생님이 다시 확인해요.</p>
      {err && <p className="err" role="alert">{err}</p>}
      <div className="row"><button type="button" className="btn ghost" style={{ flex: 1 }} onClick={onDone}>그대로 두기</button><button type="button" className="btn primary" style={{ flex: 1 }} disabled={patch.isPending} onClick={save}>{patch.isPending ? "보내는 중" : "고쳐서 보내기"}</button></div>
    </>
  );
}

/** 상담 단계: 시간을 골라 주세요 → 선생님 확인을 기다려요 → 상담이 확정됐어요. 고른 시간과 확정 시간을 나눠 보인다 */
function Consult({ requestId, status, c }: { requestId: string; status: string; c: NonNullable<RequestDetail["consultation"]> }) {
  const choose = useChooseSlots(requestId);
  const [picked, setPicked] = useState<number[]>([]);
  const [noFit, setNoFit] = useState(false);
  const [wish, setWish] = useState("");
  const [msg, setMsg] = useState("");
  const live = c.slots.filter((x) => x.status !== "discarded");
  const chosen = live.filter((x) => x.status === "chosen_by_parent");
  const canPick = !c.booking && (status === "needs_info" || status === "awaiting_review") && live.some((x) => x.status === "proposed" || x.status === "chosen_by_parent") && (status === "needs_info" || !chosen.length);
  const stage = c.booking ? 2 : chosen.length && !canPick ? 1 : 0;
  const send = () => choose.mutate(noFit ? { none_fit: true, preferred_times: wish.trim() } : { slot_ids: picked }, {
    onSuccess: () => { setMsg(noFit ? "원하는 때를 알렸어요. 새 후보가 오면 다시 골라 주세요." : ""); setPicked([]); setNoFit(false); setWish(""); },
    onError: (e) => { const code = e instanceof ApiError ? e.code : undefined; setMsg(code === "SLOT_TAKEN" ? "그 시간은 방금 다른 분이 골랐어요. 다시 골라 주세요." : code === "SLOT_PAST" ? "이미 지난 시간이에요. 다시 골라 주세요." : "시간을 보내지 못했어요. 다시 눌러 주세요."); setPicked([]); },
  });
  if (!live.length && !c.booking) return null;
  return (
    <section className="card">
      <div className="step" style={{ gridTemplateColumns: "repeat(3,minmax(0,1fr))" }}>
        <span className={stage > 0 ? "done" : "cur"}>시간 고르기</span><span className={stage > 1 ? "done" : stage === 1 ? "cur" : ""}>선생님 확인</span><span className={stage === 2 ? "done" : ""}>확정</span>
      </div>
      <h3>{stage === 2 ? "상담이 확정됐어요" : stage === 1 ? "선생님 확인을 기다려요" : "시간을 골라 주세요"}</h3>
      {c.booking && <p style={{ margin: 0, fontWeight: 700 }}>{slotLabel(c.booking.period)}{c.booking.room ? ` · ${c.booking.room}` : ""}</p>}
      {chosen.length > 0 && <p className="small" style={{ margin: 0 }}>내가 고른 시간 · {chosen.map((x) => slotShort(x.period)).join(", ")}</p>}
      {canPick && (
        <>
          <p className="muted">편한 시간을 1~3개 골라 주세요. 선생님이 그중 하나로 확정해요.</p>
          {noFit ? (
            <label className="field" style={{ display: "flex", alignItems: "center" }}><input autoFocus value={wish} maxLength={200} onChange={(e) => setWish(e.target.value)} placeholder="예: 다음 주 화요일 오후" aria-label="원하는 때" /></label>
          ) : (
            <div className="chips" role="group" aria-label="후보 시간">
              {live.map((x) => { const on = picked.includes(x.id); return <button key={x.id} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((y) => y !== x.id) : p.length < 3 ? [...p, x.id] : p))}>{slotShort(x.period)}</button>; })}
            </div>
          )}
          <div className="row">
            {status === "needs_info" && <button type="button" className="btn ghost" style={{ flex: 1 }} onClick={() => { setNoFit((v) => !v); setPicked([]); }}>{noFit ? "후보에서 고를게요" : "맞는 시간이 없어요"}</button>}
            <button type="button" className="btn primary" style={{ flex: 1 }} disabled={choose.isPending || (noFit ? !wish.trim() : !picked.length)} onClick={send}>{choose.isPending ? "보내는 중" : noFit ? "이때로 알리기" : `이 시간으로 보내기${picked.length ? ` (${picked.length})` : ""}`}</button>
          </div>
        </>
      )}
      {msg && <p className="small" role="status" style={{ margin: 0 }}>{msg}</p>}
    </section>
  );
}

/** 대화 말풍선: 내 말은 오른쪽, 선생님 말은 왼쪽. 아래에 보낸 사람·시간 */
function Bubble({ mine, who, text, at }: { mine: boolean; who?: string; text: string; at: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: mine ? "flex-end" : "flex-start", gap: 4 }}>
      <p className={`bubble ${mine ? "me" : "them"}`} style={{ whiteSpace: "pre-wrap" }}>{text}</p>
      <span className="small" style={{ padding: "0 6px" }}>{who ? `${who} · ` : ""}{when(at)}</span>
    </div>
  );
}
