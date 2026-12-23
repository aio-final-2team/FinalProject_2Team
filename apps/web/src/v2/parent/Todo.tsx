/* 학부모 v2 공용: 상태 칩, 요청 한 줄, 오늘 확인할 일(홈·웹 오른쪽 칸), 웹 오른쪽 칸.
   12/22 디자인 점검 결정(성주):
   - 상태 칩은 파랑 한 톤 안에서 4단계(내 차례·진행 중·끝남·취소). 초록·빨강 쓰지 않음. 뜻은 아이콘과 글로.
   - 홈 할 일은 같은 종류·같은 할 일을 한 줄로 묶어 'N건', 주인 화면(상담·요청)으로 보낸다.
   - 웹(1240px 이상)은 본문을 넓히고 오른쪽 칸에 확인할 일·원 일정.
   상태 글은 서버 status_label·next_action 그대로 쓴다. */
import type { ReactNode } from "react";
import { Link } from "react-router";
import { TYPE_LABEL, useRequest, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay, useCalendar } from "@/api/staff";
import { noMd } from "@/domain/notes";
import { term } from "@/domain/wording";
import { Ic } from "./ParentV2Layout";
import { useTodayRequests, when } from "./data";

export type StatusKind = "me" | "wait" | "done" | "off";
const ENDED = new Set(["rejected", "cancelled"]);

/** 요청 상태의 종류: 보호자 차례 / 선생님 쪽 진행 중 / 끝남 / 취소·진행 안 함 */
export function statusKind(r: RequestSummary): StatusKind {
  if (ENDED.has(r.status)) return "off";
  if (r.status === "completed") return "done";
  return r.next_action ? "me" : "wait";
}

const S = { width: 12, height: 12, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
const KIND_IC: Record<StatusKind, ReactNode> = {
  me: <svg {...S}><path d="M12 5v8" /><circle cx="12" cy="18.5" r=".9" fill="currentColor" /></svg>,
  wait: <svg {...S} strokeWidth={2.4}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></svg>,
  done: <svg {...S}><path d="m5 12.5 4.5 4.5L19 7.5" /></svg>,
  off: <svg {...S}><path d="M7 7l10 10M17 7 7 17" /></svg>,
};

/** 상태 표시. 12/22 성주 C안: 칩은 보호자 차례일 때만, 나머지는 회색 글자 한 줄(목록이 어지럽지 않게) */
export function StatusChip({ r, label }: { r: RequestSummary; label?: string }) {
  const k = statusKind(r);
  if (k !== "me") return <span className={`rstat ${k}`}>{label ?? term(r.status_label).split(" · ")[0]}</span>;
  /* 서버 표시 이름에 "확인함 · 선생님이 마무리하고 있어요"처럼 둘이 겹치면 칩에는 앞의 상태만(한 줄에 상태 하나) */
  const text = label ?? term(k === "me" ? r.next_action! : r.status_label).split(" · ")[0];
  return <span className={`stc ${k}`}>{KIND_IC[k]}{text}</span>;
}

const TYPE_IC: Record<string, keyof typeof Ic> = { inquiry: "tInquiry", consultation: "tConsult", complaint: "tComplaint", medication: "tMed", pickup: "tPickup" };
export const typeIcon = (type: string) => Ic[TYPE_IC[type] ?? "tInquiry"];

/** 요청 한 줄: 종류 아이콘 · 상태 칩 · 시각 · 제목(두 줄까지) */
export function ReqLine({ r, to, showWhen = true }: { r: RequestSummary; to?: string; showWhen?: boolean }) {
  const me = statusKind(r) === "me";
  return (
    <Link className="rrow" to={to ?? `/parent/requests/${r.id}`}>
      <span className={`ric${me ? " act" : ""}`} aria-hidden="true">{typeIcon(r.type)}</span>
      <span className="rmain">
        {me ? (
          <>
            <span className="rmeta"><StatusChip r={r} /></span>
            <b>{noMd(r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b>
            {showWhen && <span className="rwhen">{when(r.updated_at)}</span>}
          </>
        ) : (
          <>
            <span className="rmeta"><StatusChip r={r} />{showWhen && <span className="rwhen">· {when(r.updated_at)}</span>}</span>
            <b>{noMd(r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b>
          </>
        )}
      </span>
      {Ic.chev}
    </Link>
  );
}

/** 진행 중 / 지난 기록 / 취소(접기)로 나눈다 */
export function splitByStatus(rs: RequestSummary[]) {
  return {
    open: rs.filter((r) => statusKind(r) === "me" || statusKind(r) === "wait"),
    done: rs.filter((r) => statusKind(r) === "done"),
    off: rs.filter((r) => statusKind(r) === "off"),
  };
}

/** 오늘 확인할 일: 오늘 하원·투약 칸 + 보호자 차례인 요청(같은 일은 한 줄로 묶음). 홈과 웹 오른쪽 칸이 같이 쓴다 */
export function TodayTodo({ className = "", rail = false }: { className?: string; rail?: boolean }) {
  const { actNow: all, items, reqs } = useTodayRequests();
  const acts = all.filter((r) => r.type !== "medication" && r.type !== "pickup");
  const careOf = (type: "pickup" | "medication") => {
    const list = items.filter((r) => r.type === type && !ENDED.has(r.status) && (r.status !== "completed" || kstDay(r.updated_at) === kstDate(0)));
    const active = list.filter((r) => r.status !== "completed");
    return active.length ? active : list;
  };
  const careKinds = (["pickup", "medication"] as const).filter((t) => careOf(t).length > 0);
  const groups = new Map<string, RequestSummary[]>();
  for (const r of acts) { const k = `${r.type}|${r.next_action}`; groups.set(k, [...(groups.get(k) ?? []), r]); }
  const id = rail ? "todo-rail" : "todo-home";
  /* #681 태웅님 2번: 요청을 못 불러오면 칸을 말없이 지우지 않고 다시 불러오기를 보여 준다 */
  if (reqs.isError || (reqs.isPending && reqs.failureCount > 0)) return (
    <section className={`grp ${className}`} aria-labelledby={id}>
      <h2 className="sec" id={id}>오늘 확인할 일</h2>
      <div className="card"><p className="muted" style={{ margin: 0 }}>확인할 일을 불러오지 못했어요</p><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></div>
    </section>
  );
  if (!careKinds.length && !groups.size) {
    return rail ? <section className="grp" aria-labelledby={id}><h2 className="sec" id={id}>오늘 확인할 일</h2><p className="rail-none">지금 확인할 일이 없어요</p></section> : null;
  }
  return (
    <section className={`grp ${className}`} aria-labelledby={id}>
      <h2 className="sec" id={id}>오늘 확인할 일</h2>
      {careKinds.length > 0 && <div className={`tiles n${rail ? 1 : careKinds.length}${rail ? " stack" : ""}`}>{careKinds.map((t) => <CareTile key={t} type={t} reqs={careOf(t)} />)}</div>}
      {groups.size > 0 && <div className="card rlist">{[...groups.values()].map((rs) => <TodoRow key={rs[0].id} rs={rs} />)}</div>}
    </section>
  );
}

/** 할 일 한 줄. 여러 건이면 'N건'으로 묶고 주인 화면으로 보낸다 */
function TodoRow({ rs }: { rs: RequestSummary[] }) {
  const r = rs[0];
  const many = rs.length > 1;
  const to = !many ? `/parent/requests/${r.id}` : r.type === "consultation" ? "/parent/consultations" : "/parent/requests";
  return (
    <Link className="rrow" to={to}>
      <span className="ric act" aria-hidden="true">{typeIcon(r.type)}</span>
      <span className="rmain">
        <span className="rmeta"><StatusChip r={r} /></span>
        <b>{many ? `${TYPE_LABEL[r.type] ?? "요청"} ${rs.length}건` : noMd(r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b>
      </span>
      {many && <span className="cnt" aria-hidden="true">{rs.length}</span>}
      {Ic.chev}
    </Link>
  );
}

/** 오늘 하원·투약 칸: 보호자가 쓴 내용 그대로와 상태 */
function CareTile({ type, reqs }: { type: "pickup" | "medication"; reqs: RequestSummary[] }) {
  return (
    <section className="card tile">
      <span className="tile-h"><span className="ric" aria-hidden="true">{type === "pickup" ? Ic.tPickup : Ic.tMed}</span><b>{type === "pickup" ? "하원" : "투약"}</b></span>
      <div className="tile-lines">{reqs.map((r) => <CareLine key={r.id} type={type} r={r} />)}</div>
    </section>
  );
}
function CareLine({ type, r }: { type: "pickup" | "medication"; r: RequestSummary }) {
  const care = useRequest(r.id).data?.care;
  /* 시간은 보호자가 쓴 그대로("점심 먹고" 같은 글도 있다). 시:분:초면 시:분까지만 */
  const t = (v?: string | null) => (v ? (/^\d{2}:\d{2}/.test(v) ? v.slice(0, 5) : v) : null);
  const main = type === "pickup" ? care?.pickup_name || care?.pickup_relation : care?.medication_name;
  const sub = [type === "pickup" ? t(care?.pickup_time) : t(care?.medication_time), type === "pickup" && care?.pickup_name ? care?.pickup_relation : null].filter(Boolean).join(" · ");
  return (
    <Link className={`tile-line${statusKind(r) === "me" ? " act" : ""}`} to={`/parent/requests/${r.id}`}>
      <b>{main || r.title || `${TYPE_LABEL[r.type]} 요청`}</b>
      {sub && <span>{sub}</span>}
      <StatusChip r={r} />
    </Link>
  );
}

/** 웹 오른쪽 칸(1240px 이상): 확인할 일 + 다가오는 원 일정 3개 */
export function WebRail() {
  const cal = useCalendar(kstDate(0), kstDate(30));
  const soon = (cal.data ?? []).slice(0, 3);
  return (
    <aside className="rail" aria-label="확인할 일과 원 일정">
      <TodayTodo rail />
      <section className="grp" aria-labelledby="rail-cal">
        <div className="between"><h2 className="sec" id="rail-cal">원 일정</h2><Link className="more" to="/parent/schedule">모두 보기</Link></div>
        {soon.length ? (
          <div className="card rlist">
            {soon.map((e) => (
              <div key={`${e.date}-${e.title}`} className="rrow">
                <span className="sdate"><b>{Number(e.date.slice(8, 10))}</b><span>{Number(e.date.slice(5, 7))}월</span></span>
                <span className="rmain"><b>{e.title}</b><span className="rwhen">{"일월화수목금토"[new Date(`${e.date}T12:00:00Z`).getUTCDay()]}요일</span></span>
              </div>
            ))}
          </div>
        ) : <p className="rail-none">{cal.isPending ? "불러오는 중이에요" : cal.isError ? "일정을 불러오지 못했어요" : "앞으로 30일 안에 잡힌 일정이 없어요"}</p>}
      </section>
    </aside>
  );
}
