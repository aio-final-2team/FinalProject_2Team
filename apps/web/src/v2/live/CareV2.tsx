import { dayKST } from "@/domain/datetime";
import { isOpenCare } from "@/domain/status";
import { actualTimeLabel } from "@/features/care/actualTime";
import { needsBusCheck, busCheckWarning, busCheckLabel, busCheckShort, isBusPickup, pickupCheck, pickupCheckShort, term } from "@/domain/wording";
import { PICKUP_CHECK_OPTIONS, pickupCheckLine, pickupCheckPrompt, pickupCheckSummary, type PickupCheckMethod, type PickupCheckRecord } from "@/features/care/pickupCheck";
import { pickupNotice } from "@/features/care/pickupNotice";
import { RELATION_LABEL } from "@/api/account";
import { Fail, LoadFail } from "./OnState";
import { ListRow } from "./ListRow";
import { hm } from "./when";
import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useState, useRef } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { useToast } from "@/components/Toast";
import { CHECK_LABEL, MISSING_LABEL, SAID_LABEL, careDay, careSaid, careSaidShort, careWas, useCareDecision, useCareRequests, type CareItem } from "@/api/care";
import { Back, Check, Chev } from "./Icons";
import { FoldRow, useFold } from "./useFold";
import { Face, useClassId, useKidPhotos } from "./media";
import { useRequest } from "@/api/requests";
import { Empty } from "./InboxV2";
import { useSheetBack } from "@/components/useSheetBack";
import { isLate, careOrder } from "./careClock";

/**
 * 오늘 케어(v2). 투약·하원을 나누고 안은 시간순으로 보여 준다. 줄을 누르면 처리 시트를 연다.
 * 데이터: GET /care-requests(CareRequestItem), 처리: POST /requests/{id}/care-decisions(useCareDecision). 상담은 받은함에서 본다.
 * 시각을 모르는 요청은 추측하지 않고 맨 위에 '시간 확인'에 둔다.
 */
export const CARE_TYPE = { medication: "투약", pickup: "하원" } as const;
export const careTimeOf = (c: CareItem) => (c.type === "medication" ? c.medication_time : c.pickup_time) ?? null;
/* 12/23 홈·상세 같은 시각 표시: 보호자가 쓴 그대로(12:30, 점심 식후). 시간 칸이 비었으면 '시간 확인' — 추측하지 않는다.
   하원 시간은 선택 칸이라 비어도 missing_fields에 없지만, 보호자 글에는 "5시에 데리러 가요"처럼 있을 수 있어 '없음'이라고 단정하지 않는다 */
export const careWhen = (c: CareItem) => c.date_unclear ? "날짜 확인" : careTimeOf(c)?.trim() || "시간 확인";
/* 12/24 QA: 제목(title)은 보호자가 처음 보낸 글의 첫 줄 40자라 뒷부분이 잘리고, 나중에 고친 양·시각이 반영되지 않는다.
   서버가 준 칸(보호자가 고치면 바뀐다)을 그대로 보이고, 칸이 다 비었을 때만 제목을 쓴다 */
/* 등록된 보호자는 서버가 관계를 정해진 값(mother·other)으로 주고, 직접 적은 분은 적은 말 그대로 준다. 학부모 화면과 같은 이름표를 쓴다 */
const relationOf = (x?: string | null) => (RELATION_LABEL as Record<string, string>)[x?.trim() ?? ""] ?? x?.trim() ?? "";
export const careWhat = (c: CareItem) => {
  const v = (x?: string | null) => x?.trim() || "";
  if (c.type === "pickup") {
    if (isBusPickup(c)) return ["통학버스", v(c.bus_stop_name)].filter(Boolean).join(" · ");
    return [v(c.pickup_name), relationOf(c.pickup_relation)].filter(Boolean).join(" · ") || c.title;
  }
  /* 약 이름이나 양 한쪽만 비면 빈 쪽을 알린다. '5ml'만 보이면 무슨 약인지 모른 채 지나칠 수 있다. 둘 다 비면 보호자 글(제목)을 보인다 */
  if (!v(c.medication_name) && !v(c.medication_dose)) return c.title;
  return `${v(c.medication_name) || "약 이름 비어 있음"} · ${v(c.medication_dose) || "양 비어 있음"}`;
};
/** 마지막 글을 먼저 보일 때 그 아래에 작게 두는 칸 값 */
export const careWasLine = (c: CareItem) => `${careWas(c)}: ${[careWhat(c), careTimeOf(c)?.trim()].filter(Boolean).join(" · ")}`;
type CareField = "medication_name" | "medication_dose" | "medication_time" | "pickup_name" | "pickup_relation" | "pickup_time";
const FIELDS: Record<CareItem["type"], [CareField, string][]> = {
  medication: [["medication_name", "약"], ["medication_dose", "양"], ["medication_time", "먹일 때"]],
  pickup: [["pickup_name", "오는 분"], ["pickup_relation", "관계"], ["pickup_time", "시간"]],
};
/** "오는 분, 시간 칸을" */
const fieldNames = (type: CareItem["type"], fields: string[]) => { const names = FIELDS[type].filter(([key]) => fields.includes(key)).map(([, label]) => label); return names.length ? `${names.join(", ")} 칸을` : "칸을"; };
const today = dayKST;

/** 끝난 일 한 줄: 투약 완료는 단추 누른 시각이 아니라 선생님이 적은 실제 시각만 보여 준다 */
const doneLine = (c: CareItem) => {
  if (c.status === "completed" && c.type === "medication") {
    return c.actual_time ? `${actualTimeLabel(c)} ${term(c.status_label)}` : term(c.status_label);
  }
  return [hm(c.completed_at ?? c.updated_at), term(c.status_label)].filter(Boolean).join(" · ");
};
const rejectLabel = (kind: CareItem["type"]) => kind === "medication" ? "투약하지 않음" : "거절";
type CareExtra = { bus_check?: boolean; actual_time?: string; actual_date?: string; result_line?: string };
type CareAct = (d: "confirm" | "complete" | "reject" | "undo", why?: string, pickup_check?: PickupCheckMethod, extra?: CareExtra) => void;
/** 투약·하원 처리. 서버에 저장된 뒤에만 done을 부르고, 실패하면 시트를 열어 둔 채 알린다(문구는 기존 CareSection과 같음) */
export function useCareAct() {
  const decide = useCareDecision();
  const toast = useToast();
  const [fail, setFail] = useState("");
  const lock = useRef(false); /* 버튼이 잠기기 전에 한 번 더 눌려도 기록은 한 번만 */
  const act = (c: CareItem, decision: Parameters<CareAct>[0], reason_text: string | undefined, { done, stale, pickup_check, bus_check, actual_time, actual_date, result_line }: { done: () => void; stale: () => void; pickup_check?: PickupCheckMethod; bus_check?: boolean; actual_time?: string; actual_date?: string; result_line?: string }) => {
    if (lock.current) return;
    lock.current = true;
    setFail("");
    decide.mutate({ id: c.id, decision, version: c.version, type: c.type, reason_text, ...(pickup_check ? { pickup_check } : {}), ...(bus_check ? { bus_check: true } : {}), ...(actual_time ? { actual_time, actual_date } : {}), ...(result_line ? { result_line } : {}) }, {
      onSettled: () => { lock.current = false; },
      onSuccess: () => {
        toast({ kind: "ok", title: decision === "confirm" ? "확인했다고 남겼어요" : decision === "reject" ? (c.type === "medication" ? "투약하지 않음으로 남겼어요" : "거절했어요") : decision === "undo" ? "완료를 되돌렸어요" : c.type === "medication" ? "투약 완료를 기록했어요" : "인계를 기록했어요" });
        done();
      },
      onError: (e) => {
        const conflict = e instanceof ApiError && e.status === 409;
        if (conflict) stale();
        /* 내용이 바뀐 때는 창이 닫히므로 위 안내로, 그 밖의 실패는 누른 단추 아래에 알린다 */
        /* 판 번호가 바뀐 때만 보호자가 고친 것이다. 이미 처리된 요청 같은 다른 409는 서버 문구를 그대로 보인다 */
        if (conflict) toast({ kind: "error", title: e.code === "CARD_VERSION_CONFLICT" ? "보호자가 방금 내용을 바꿨어요" : e.message, sub: `최신 내용으로 다시 불러왔어요.\n${decision === "undo" ? "지금 상태를 확인해 주세요" : "확인하고 다시 눌러 주세요"}` });
        else if (e instanceof ApiError && (e.status === 422 || decision === "undo" && e.status < 500)) setFail((e.details as { problem?: string } | undefined)?.problem ?? e.message);
        else setFail(`${{ confirm: "확인", complete: "완료", reject: rejectLabel(c.type), undo: "되돌린" }[decision]} 기록을 남기지 못했어요. 다시 눌러 주세요.`);
      },
    });
  };
  return { act, busy: decide.isPending, fail, clear: () => setFail("") };
}

export default function CareV2() {
  const cls = useClassId();
  const [params, setParams] = useSearchParams();
  const asked = params.get("request");
  const [unavailable, setUnavailable] = useState(false);
  const q = useCareRequests(asked ? undefined : cls, !!asked, true);
  const { act: save, busy, fail, clear } = useCareAct();
  const [sheet, setSheet] = useState<CareItem | null>(null);
  const [saved, setSaved] = useState(false); /* 저장이 끝나면 창이 내려간 뒤에 닫힌다 */
  /* 저장은 됐는데 목록을 다시 못 읽었을 때만 쓰는 방금 상태. 목록을 새로 읽으면(seen보다 뒤) 서버 값이 기준이다 */
  const [local, setLocal] = useState<Record<string, Pick<CareItem, "status" | "status_label" | "next_action"> & { at: string; seen: number; pickup_checks?: PickupCheckRecord[]; actual_time?: string | null; result_line?: string | null }>>({});
  const fresh = (c: CareItem): CareItem => { const l = local[c.id]; return l && l.seen >= q.dataUpdatedAt ? { ...c, status: l.status, status_label: l.status_label, next_action: l.next_action, completed_at: l.status === "completed" ? l.at : null, actual_time: l.status === "completed" ? (l.actual_time ?? null) : null, result_line: l.status === "completed" ? (l.result_line ?? null) : null, updated_at: l.at, ...(l.pickup_checks ? { pickup_checks: l.pickup_checks } : {}) } : c; };
  /* 12/24 오늘 할 일만(care_date). 다른 날 남은 일은 아이 화면에서 본다 */
  const items = (q.data ?? []).filter((c) => careDay(c) === today()).map(fresh);
  /* 홈에서 한 건을 누르면 그 요청을 바로 연다. 주소는 열자마자 지워 뒤로 갔을 때 다시 열리지 않게 한다 */
  useEffect(() => {
    if (!asked || !q.data) return;
    const hit = q.data.find((x) => x.id === asked);
    setSheet(hit ?? null);
    setUnavailable(!hit);
    setParams({}, { replace: true });
  }, [asked, q.data, setParams]);
  const isOpen = (c: CareItem) => (isOpenCare(c.status));
  const open = items.filter(isOpen).sort((a, b) => careOrder(a) - careOrder(b));
  const unknown = (q.data ?? []).filter((c) => c.date_unclear && isOpen(c)).map(fresh);
  const finished = items.filter((c) => !isOpen(c));
  const toConfirm = open.filter((c) => c.next_action === "confirm").length;
  const toComplete = open.filter((c) => c.next_action === "complete").length;

  const act: (c: CareItem, ...rest: Parameters<CareAct>) => void = (c, decision, reason_text, pickup_check, extra) => {
    const seen = q.dataUpdatedAt;
    save(c, decision, reason_text, { pickup_check, bus_check: extra?.bus_check, actual_time: extra?.actual_time, actual_date: extra?.actual_date, result_line: extra?.result_line, stale: () => setSheet(null), done: () => {
      const at = new Date().toISOString();
      const now = decision === "complete" ? { status: "completed" as const, status_label: "완료", next_action: null }
        : decision === "reject" ? { status: "rejected" as const, status_label: rejectLabel(c.type), next_action: null }
        : { status: "assigned" as const, status_label: "확인함", next_action: "complete" as const };
      const checks: PickupCheckRecord[] | undefined = c.type === "pickup" && (c.unregistered_pickup || c.pickup_recheck)
        ? decision === "confirm" ? [{ step: "confirm", method: pickup_check ?? null, at }]
        : decision === "complete" ? [...(c.pickup_checks ?? []).filter((x) => x.step !== "complete"), { step: "complete", method: pickup_check ?? null, at }]
        : decision === "undo" ? (c.pickup_checks ?? []).filter((x) => x.step !== "complete")
        : c.pickup_checks : undefined;
      const actual = decision === "complete" && c.type === "medication" ? extra?.actual_time?.trim() || null : null;
      const memo = extra?.result_line?.trim() || "";
      const previewLine = decision === "complete"
        ? (c.type === "medication" && actual ? (!memo ? `${actual}에 투약했어요` : memo.includes(actual) ? memo : `${actual} 투약 · ${memo}`)
          : memo || (c.type === "medication" ? "투약 완료 처리했어요" : "귀가 요청을 완료 처리했어요")) : null;
      setLocal((v) => ({ ...v, [c.id]: { ...now, at, seen, pickup_checks: checks, actual_time: actual, result_line: previewLine } }));
      setSaved(true);
    } });
  };
  const row = (c: CareItem) => {
    const said = careSaid(c);
    const baseNote = said ? <span className="cap num">{careWasLine(c)}</span> : !!c.changed_fields?.length && <span className="cap" style={{ color: "var(--blue-ink)", fontWeight: 700 }}>보호자가 고쳤어요</span>;
    const unregNote = needsBusCheck(c) ? `${busCheckShort(c)} · 확인 필요` : pickupCheckSummary(c, pickupCheckShort(c));
    const modelNote = pickupNotice(c);
    return (
      <ListRow key={c.id} onClick={() => setSheet(c)} name={c.child_name} childId={c.child_id} wrap title={said ? careSaidShort(said.body) : careWhat(c)}
        meta={<><span className={`when${said || careTimeOf(c) ? "" : " needs-time"}`}>{said ? SAID_LABEL : careWhen(c)}</span>{isLate(c, careTimeOf(c)) && <em className="lt">지남</em>} · {c.child_name}</>}
        note={(baseNote || unregNote || modelNote) ? <>{baseNote}{unregNote && <span className="cap" style={{ display: "block", color: "var(--danger)", fontWeight: 700 }}>{unregNote}</span>}{modelNote && <span role="note" className="cap" style={c.pickup_notice?.state === "pending" ? { display: "block", color: "var(--ink2)" } : { display: "block", color: "var(--danger)", fontWeight: 700 }}>{modelNote}</span>}</> : undefined}
        state={c.next_action === "confirm" ? "확인 전" : c.next_action === "complete" ? (c.type === "medication" ? "투약 전" : "인계 전") : undefined} mine />
    );
  };
  /* 투약과 하원만 나누고 안은 시간순. 시각을 모르는 것이 맨 위에 온다(careOrder) */
  /* 창이 내려가는 동안은 목록을 그대로 두었다가, 다 내려간 뒤에 끝난 줄을 접는다 */
  const held = useRef(open);
  if (!saved) held.current = open;
  const folds = { medication: useFold(held.current.filter((c) => c.type === "medication")), pickup: useFold(held.current.filter((c) => c.type === "pickup")) };
  const group = (type: CareItem["type"]) => {
    const list = folds[type];
    return list.length > 0 && (
      <section>
        <p className="ihead num">{CARE_TYPE[type]} {list.filter((x) => !x.out).length}건</p>
        <div className="card rlist">{list.map((x) => <FoldRow key={x.item.id} out={x.out}>{row(x.item)}</FoldRow>)}</div>
      </section>
    );
  };
  const c = sheet;
  return (
    <>
      <header className="hd"><div className="f1"><Link to="/teacher/home" className="back"><Back />홈</Link><h1>오늘 케어</h1><p className="sub num">{open.length ? `확인할 요청 ${toConfirm}건 · 처리할 요청 ${toComplete}건` : "투약 · 하원"}</p></div></header>
      <main className="main care-page">
        {unavailable && <p role="alert">지워졌거나 지금은 볼 수 없는 요청이에요.</p>}
        {q.isError && <LoadFail title="오늘 케어를 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {!q.isLoading && (!q.isError || q.data) && <>{group("medication")}{group("pickup")}{open.length === 0 && unknown.length === 0 && !folds.medication.length && !folds.pickup.length && <Empty title="남은 돌봄 일정이 없어요" sub="보호자가 투약·하원을 부탁하면 여기에 보여요." />}</>}
        {unknown.length > 0 && <section><p className="ihead num">날짜 확인 {unknown.length}건</p><div className="card rlist">{unknown.map(row)}</div></section>}
        <Link to="/teacher/consults" className="more" style={{ justifyContent: "center", minHeight: 44 }}>상담 일정 보기<Chev /></Link>
        {finished.length > 0 && (
          <details className="card">
            <summary className="sh" style={{ listStyle: "none", cursor: "pointer" }}><h2>마친 일 {finished.length}건</h2><span className="chev"><Chev /></span></summary>
            <div className="list">
              {finished.map((f) => (
                <button key={f.id} type="button" className="li" style={{ width: "100%", textAlign: "left" }} onClick={() => setSheet(f)}><span className="ibx ok"><Check /></span><div className="f1"><p className="t">{f.child_name} · {CARE_TYPE[f.type]}</p><p className="m num">{doneLine(f)}</p></div><span className="chev"><Chev /></span></button>
              ))}
            </div>
          </details>
        )}
      </main>
      {c && <CareSheet c={c} busy={busy || saved} saved={saved} fail={fail} onClose={() => { clear(); setSaved(false); setSheet(null); }} onAct={(d, why, check, extra) => act(c, d, why, check, extra)} />}
    </>
  );
}

/** 투약·하원 처리 시트. 오늘 케어와 아이 화면이 같이 쓴다(12/21) */
export function CareSheet({ c, busy, saved, fail, onClose, onAct }: { c: CareItem; busy: boolean; saved?: boolean; fail?: string; onClose: () => void; onAct: CareAct }) {
  const photoOf = useKidPhotos();
  const [reject, setReject] = useState(false);
  const [undo, setUndo] = useState(false);
  const [why, setWhy] = useState("");
  const [picked, setPicked] = useState<PickupCheckMethod | null>(null);
  const [busAck, setBusAck] = useState(false);
  const [editTime, setEditTime] = useState(false);
  const [actualTime, setActualTime] = useState("");
  const [resultLine, setResultLine] = useState("");
  const sc = useSheetDrag(onClose, (reject || undo) && !!why.trim());
  useSheetBack(true, () => { void sc.close(); }, true);
  useEffect(() => { setPicked(null); setBusAck(false); setEditTime(false); setActualTime(""); setResultLine(""); }, [c.id, c.version, c.next_action]);
  useEffect(() => { if (saved) sc.leave(); }, [saved]); // eslint-disable-line react-hooks/exhaustive-deps -- 저장이 끝난 순간 한 번만
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); void sc.close(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sc.close]);
  /* 보호자가 쓴 글 전체는 상세에만 있다(목록의 title은 40자) */
  const detail = useRequest(c.id);
  const last = careSaid(c);
  /* 글과 칸 고친 일을 저장된 시각 순서로 잇는다. 맨 위에 따로 보이는 마지막 글은 되풀이하지 않는다 */
  const said = [
    ...(detail.data?.messages ?? []).filter((m) => (m.sender_role === "parent" || (m.sender_type === "user" && !m.sender_role)) && m.id !== last?.message_id).map((m) => ({ at: m.created_at, text: m.body, edit: false })),
    ...(c.field_edits ?? []).map((e) => ({ at: e.at, text: `${hm(e.at)} 보호자가 ${fieldNames(c.type, e.fields)} 고쳤어요`, edit: true })),
  ].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  const changed = new Set(c.changed_fields ?? []);
  const unassignedBus = needsBusCheck(c);
  const unreg = c.type === "pickup" && !isBusPickup(c) && !!(c.unregistered_pickup || c.pickup_recheck);
  const step = c.next_action === "confirm" ? "confirm" : c.next_action === "complete" ? "complete" : null;
  const needsCheck = unreg && !reject && !undo && step !== null;
  const needsBusAck = unassignedBus && !reject && !undo && step !== null;
  const checks = c.pickup_checks ?? [];
  const blockAction = busy || c.date_unclear || (needsCheck && !picked) || (needsBusAck && !busAck);
  return (
    <>
          <div className="scrim" onClick={() => void sc.close()} />
          <div className="sheet" role="dialog" aria-modal="true" aria-label={`${c.child_name} ${CARE_TYPE[c.type]}`} style={{ maxHeight: "88%", overflow: "auto" }}>
            {sc.grab}
            <span className="chip blue num" style={{ alignSelf: "flex-start" }}>{last ? CARE_TYPE[c.type] : `${CARE_TYPE[c.type]} · ${careWhen(c)}`}</span>
            <div className="row" style={{ gap: 12, alignItems: "center" }}><Face name={c.child_name ?? "?"} photo={photoOf(c.child_id)} size={40} /><div className="f1" style={{ minWidth: 0 }}><p className="hl dp" style={{ fontSize: 19, lineHeight: "26px" }}>{c.child_name}</p></div></div>
            {last && (
              <section aria-label={SAID_LABEL} style={{ flex: "none", borderRadius: 12, padding: "12px 14px", background: "var(--lav-tint)" }}>
                <p className="cap num" style={{ fontWeight: 700 }}>{SAID_LABEL} · {hm(last.sent_at)}</p>
                <p style={{ fontSize: 17, fontWeight: 700, lineHeight: 1.5, whiteSpace: "pre-line", overflowWrap: "anywhere", marginTop: 4 }}>{last.body}</p>
                {last.edited_after.length > 0 && <p className="cap" style={{ marginTop: 6 }}>이 글을 쓴 뒤에 {fieldNames(c.type, last.edited_after)} 고쳤어요.</p>}
              </section>
            )}
            {last && <p className="cap" style={{ fontWeight: 700 }}>{careWas(c)}</p>}
            <CareFacts c={c} changed={changed} />
            <p className="cap num">보호자 요청 {hm(c.created_at ?? c.updated_at)}{!c.date_unclear && careDay(c) !== today() && ` · ${Number(careDay(c).slice(5, 7))}월 ${Number(careDay(c).slice(8, 10))}일 일`}</p>
            <section style={{ flex: "none", borderRadius: 12, padding: "10px 12px", boxShadow: "inset 0 0 0 1px var(--line)" }}>
              <p className="cap" style={{ fontWeight: 700 }}>{last ? "앞서 보낸 글" : "보호자가 보낸 글"}</p>
              {detail.isPending ? <p className="fn">불러오고 있어요</p> : said.some((t) => !t.edit) ? said.map((t, i) => t.edit ? <p key={i} className="cap num" style={{ marginTop: 6 }}>{t.text}</p> : <p key={i} style={{ fontSize: 15, lineHeight: 1.55, whiteSpace: "pre-line", overflowWrap: "anywhere", marginTop: 4 }}>{t.text}</p>)
                : <><p style={{ fontSize: 15, lineHeight: 1.55, overflowWrap: "anywhere", marginTop: 4 }}>{c.title}</p><button type="button" className="cap" style={{ color: "var(--blue-ink)", fontWeight: 700, minHeight: 32 }} onClick={() => void detail.refetch()}>글 전체를 불러오지 못했어요. 다시 불러오기</button></>}
            </section>
            {(c.care_checks ?? []).map((k) => <p key={k} className="ai"><img src="/v2/on.svg" alt="" /><span>{k === "pickup_person" ? pickupNotice(c) : k === "date" && c.date_unclear ? "언제 할 일인지 아직 몰라요. 보호자에게 날짜를 확인해 주세요." : CHECK_LABEL[k] ?? k}</span></p>)}
            {unassignedBus && <p className="uband" role="note">{busCheckWarning(c)}</p>}
            {unreg && <p className="uband" role="note">{pickupCheck(c)}</p>}
            {c.missing_fields.length > 0 && <p className="ai"><img src="/v2/on.svg" alt="" /><span>{c.missing_fields.map((f) => MISSING_LABEL[f] ?? f).join(", ")} 칸이 비어 있어요. 보호자 글을 보고 확인해 주세요.</span></p>}
            {needsBusAck && <div className="rchoices" style={{ flex: "none" }}><button type="button" role="checkbox" aria-checked={busAck} className={`ropt${busAck ? " on" : ""}`} onClick={() => setBusAck((v) => !v)}><i />{busCheckLabel(c)}</button></div>}
            {checks.length > 0 && (
              <section aria-label="직접 확인 기록" style={{ flex: "none", borderRadius: 12, padding: "10px 12px", boxShadow: "inset 0 0 0 1px var(--line)" }}>
                <p className="cap" style={{ fontWeight: 700 }}>직접 확인 기록</p>
                {checks.map((chk, idx) => <p key={`${chk.step}-${idx}`} className="fn num" style={{ marginTop: 4, color: "var(--ink)" }}>{pickupCheckLine(chk, today())}</p>)}
              </section>
            )}
            {needsCheck && step && (
              <section aria-label={pickupCheckPrompt(step)} style={{ flex: "none", display: "flex", flexDirection: "column", gap: 8 }}>
                <p className="cap" style={{ fontWeight: 700, color: "var(--ink)" }}>{pickupCheckPrompt(step)}</p>
                <div className="rchoices" role="radiogroup" aria-label={pickupCheckPrompt(step)}>
                  {PICKUP_CHECK_OPTIONS[step].map((opt) => (
                    <button key={opt.value} type="button" role="radio" aria-checked={picked === opt.value} className={`ropt${picked === opt.value ? " on" : ""}`} onClick={() => setPicked(opt.value)}><i />{opt.label}</button>
                  ))}
                </div>
              </section>
            )}
            {reject ? (
              <RejectBox why={why} setWhy={setWhy} kind={c.type} busy={busy} onCancel={() => setReject(false)} onDone={(why) => onAct("reject", why)} />
            ) : undo ? (
              <UndoBox why={why} setWhy={setWhy} kind={c.type} actualTime={actualTimeLabel(c)} busy={busy} onCancel={() => setUndo(false)} onDone={(why) => onAct("undo", why)} />
            ) : c.status === "completed" || c.status === "rejected" ? (
              <div className="row" style={{ justifyContent: "space-between", gap: 12, minHeight: 44 }}>
                <p className="fn num f1">{doneLine(c)}{c.status === "completed" && c.result_line && <><br />{c.result_line}</>}</p>
                {/* 잘못 누른 완료만 되돌린다. 서버도 완료한 요청만 받는다(core/care.check_decision) */}
                {c.status === "completed" && <button type="button" className="txtbtn" style={{ flex: "none", color: "var(--ink2)", fontSize: 14, fontWeight: 600, textDecoration: "underline", minHeight: 44 }} onClick={() => setUndo(true)}>완료 되돌리기</button>}
              </div>
            ) : c.next_action === "confirm" ? (
              <>
                <p className="cap">{needsBusAck && !busAck ? "탑승·정류장을 확인한 뒤 체크하면 확인할 수 있어요." : needsCheck && !picked ? "직접 확인한 내용을 하나 고르면 확인할 수 있어요." : last ? "마지막 글까지 읽고 확인했으면 눌러 주세요." : "내용을 확인했으면 눌러 주세요."} {needsCheck ? "확인 기록은 원장님 화면에도 남고, 보호자에게 확인 알림이 가요." : "보호자에게 확인 알림이 가요."}</p>
                <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={busy} onClick={() => setReject(true)}>{rejectLabel(c.type)}</button><button type="button" className={`b1${blockAction ? " off" : ""}`} style={{ flex: 2 }} disabled={blockAction} aria-busy={busy} onClick={() => onAct("confirm", undefined, picked ?? undefined, needsBusAck ? { bus_check: busAck } : undefined)}>{busy ? "확인하는 중" : "확인했어요"}</button></div>
              </>
            ) : (
              <>
                {c.type === "medication" && (editTime ? (
                  <section aria-label="실제 먹인 시각" style={{ flex: "none", display: "flex", flexDirection: "column", gap: 8 }}>
                    <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
                      <label htmlFor="care-actual-time" className="cap" style={{ fontWeight: 700, color: "var(--ink)" }}>실제 먹인 시각</label>
                      <button type="button" className="cap" style={{ color: "var(--ink2)", fontWeight: 600, textDecoration: "underline", minHeight: 32 }} onClick={() => { setActualTime(""); setResultLine(""); setEditTime(false); }}>시각 없이 기록</button>
                    </div>
                    <p className="cap">{`${Number(careDay(c).slice(5, 7))}월 ${Number(careDay(c).slice(8, 10))}일`}에 먹인 시각이에요. 다른 날이면 요청 날짜를 먼저 확인해 주세요.</p>
                    <input id="care-actual-time" type="time" aria-label="실제 먹인 시각" className="field" value={actualTime} onChange={(e) => setActualTime(e.target.value)} />
                    <input type="text" aria-label="알림장에 남길 한 줄" className="field" maxLength={200} placeholder="알림장에 남길 한 줄 (선택)" value={resultLine} onChange={(e) => setResultLine(e.target.value)} />
                    <p className="cap">비우면 시각 없이 완료로 남겨요.</p>
                  </section>
                ) : (
                  <button type="button" className="txtbtn" style={{ alignSelf: "flex-start", height: 36, fontSize: 14, padding: 0 }} onClick={() => setEditTime(true)}>+ 실제 먹인 시각 적기</button>
                ))}
                <p className="cap">{needsBusAck && !busAck ? "탑승·정류장을 확인한 뒤 체크하면 인계할 수 있어요." : needsCheck && !picked ? "보내기 전에 직접 확인한 내용을 하나 고르면 인계할 수 있어요." : c.type === "medication" ? "실제로 먹인 뒤에 눌러 주세요." : "아이를 인계한 뒤에 눌러 주세요."} {needsCheck ? "확인 기록이 남고 보호자에게 완료 알림이 가요." : "누르면 보호자에게 완료 알림이 가요."}</p>
                <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={busy} onClick={() => setReject(true)}>{rejectLabel(c.type)}</button><button type="button" className={`b1${blockAction ? " off" : ""}`} style={{ flex: 2 }} disabled={blockAction} aria-busy={busy} onClick={() => onAct("complete", undefined, picked ?? undefined, c.type === "medication" ? { actual_time: actualTime.trim() || undefined, actual_date: actualTime.trim() ? careDay(c) : undefined, result_line: resultLine.trim() || undefined } : needsBusAck ? { bus_check: busAck } : undefined)}>{busy ? "기록하는 중" : c.type === "medication" ? "투약 완료 기록" : "인계했어요"}</button></div>
              </>
            )}
            {fail && <Fail>{fail}</Fail>}
          </div>
    </>
  );
}

/** 서버가 준 칸을 그대로. 빈 칸은 비었다고만 하고 추측하지 않는다 */
function CareFacts({ c, changed }: { c: CareItem; changed: Set<string> }) {
  if (isBusPickup(c)) {
    return (
      <dl style={{ flex: "none", margin: 0, display: "grid", gridTemplateColumns: "auto 1fr", gap: "6px 12px", fontSize: 15, lineHeight: 1.45 }}>
        <div style={{ display: "contents" }}><dt style={{ color: "var(--ink2)", whiteSpace: "nowrap" }}>하원 방법</dt><dd style={{ margin: 0, fontWeight: 700 }}>통학버스{changed.has("pickup_method") && <span className="chip blue" style={{ marginLeft: 6 }}>고침</span>}</dd></div>
        <div style={{ display: "contents" }}><dt style={{ color: "var(--ink2)", whiteSpace: "nowrap" }}>배정 정류장</dt><dd style={{ margin: 0, fontWeight: 700, color: c.bus_stop_name ? undefined : "var(--danger)" }}>{c.bus_stop_name || "하원 버스 미배정"}</dd></div>
        <div style={{ display: "contents" }}><dt style={{ color: "var(--ink2)", whiteSpace: "nowrap" }}>시간</dt><dd style={{ margin: 0, fontWeight: 700, color: c.pickup_time?.trim() ? undefined : "var(--ink3)" }}>{c.pickup_time?.trim() || "비어 있어요"}{changed.has("pickup_time") && <span className="chip blue" style={{ marginLeft: 6 }}>고침</span>}</dd></div>
      </dl>
    );
  }
  return (
    <dl style={{ flex: "none", margin: 0, display: "grid", gridTemplateColumns: "56px 1fr", gap: "6px 10px", fontSize: 15, lineHeight: 1.45 }}>
      {FIELDS[c.type].map(([key, label]) => (
        <div key={key} style={{ display: "contents" }}>
          <dt style={{ color: "var(--ink2)" }}>{label}</dt>
          <dd style={{ margin: 0, fontWeight: 700, overflowWrap: "anywhere", color: c[key]?.trim() ? undefined : "var(--ink3)" }}>{(key === "pickup_relation" ? relationOf(c[key]) : c[key]?.trim()) || "비어 있어요"}{changed.has(key) && <span className="chip blue" style={{ marginLeft: 6 }}>고침</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

function RejectBox({ kind, busy, why, setWhy, onCancel, onDone }: { kind: "medication" | "pickup"; busy: boolean; why: string; setWhy: (v: string) => void; onCancel: () => void; onDone: (why: string) => void }) {
  return (
    <>
      <p className="cap" style={{ fontWeight: 600 }}>{kind === "medication" ? "투약하지 않은 이유" : "거절 사유"} · 보호자에게 그대로 전해져요</p>
      <textarea className="field" style={{ minHeight: 84, padding: 12, borderRadius: 12, background: "var(--card)", font: "inherit" }} placeholder={kind === "medication" ? "예: 약 이름이 가방에 적혀 있지 않아 먹이지 못했어요" : "예: 등록된 분이 아니어서 원에 먼저 연락 부탁드려요"} value={why} maxLength={1000} onChange={(e) => setWhy(e.target.value)} />
      {why.length >= 900 && <p className="cap num" role="status">{why.length} / 1,000자</p>}
      <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} onClick={onCancel}>취소하기</button><button type="button" className={`b1${why.trim() ? "" : " off"}`} style={{ flex: 2 }} disabled={busy || !why.trim()} onClick={() => onDone(why.trim())}>{rejectLabel(kind)} 기록</button></div>
    </>
  );
}

/** 완료 되돌리기: 이유를 적고(서버 필수, 1000자) 한 번 더 확인한다. #788 배포 후 보호자에게 care_undone 알림이 가고, 보낸 알림장은 그대로다. */
function UndoBox({ kind, actualTime, busy, why, setWhy, onCancel, onDone }: Parameters<typeof RejectBox>[0] & { actualTime?: string | null }) {
  const [ask, setAsk] = useState(false);
  const what = kind === "medication" ? (actualTime ? `${actualTime} 투약 완료` : "투약 완료") : "인계 완료";
  return ask ? (
    <>
      <p className="hl">{what}를 되돌릴까요?</p>
      <p className="fn" style={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}>이유: {why.trim()}</p>
      <p className="cap">다시 할 일로 돌아가요. 되돌린 이유는 보호자에게 보이고, 이미 보낸 알림장은 바뀌지 않아요.</p>
      <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} disabled={busy} onClick={() => setAsk(false)}>이유 고치기</button><button type="button" className="b1" style={{ flex: 2 }} disabled={busy} onClick={() => onDone(why.trim())}>{busy ? "되돌리는 중" : "되돌리기"}</button></div>
    </>
  ) : (
    <>
      <p className="cap" style={{ fontWeight: 600 }}>되돌리는 이유 · 보호자에게도 보여요</p>
      <textarea className="field" aria-label="되돌리는 이유" style={{ minHeight: 84, padding: 12, borderRadius: 12, background: "var(--card)", font: "inherit" }} placeholder="예: 다른 아이 것을 잘못 눌렀어요" value={why} maxLength={1000} onChange={(e) => setWhy(e.target.value)} />
      {why.length >= 900 && <p className="cap num" role="status">{why.length} / 1,000자</p>}
      <div className="row" style={{ gap: 8 }}><button type="button" className="btn gray" style={{ height: 52, flex: 1 }} onClick={onCancel}>취소하기</button><button type="button" className={`b1${why.trim() ? "" : " off"}`} style={{ flex: 2 }} disabled={!why.trim()} onClick={() => setAsk(true)}>다음</button></div>
    </>
  );
}
