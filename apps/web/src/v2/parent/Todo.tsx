import { isReading, RequestReading } from "./RequestReading";
/* 학부모 v2 공용: 상태 칩, 요청 한 줄, 오늘 확인할 일(홈·웹 오른쪽 칸), 웹 오른쪽 칸.
   12/22 디자인 점검 결정(성주):
   - 상태 칩은 파랑 한 톤 안에서 4단계(내 차례·진행 중·끝남·취소). 초록·빨강 쓰지 않음. 뜻은 아이콘과 글로.
   - 홈 할 일은 같은 종류·같은 할 일을 한 줄로 묶어 'N건', 주인 화면(상담·요청)으로 보낸다.
   - 웹(1240px 이상)은 본문을 넓히고 오른쪽 칸에 확인할 일·원 일정.
   상태 글은 서버 status_label·next_action 그대로 쓴다. */
import { Fragment, type ReactNode } from "react";
import { isCancelled } from "@/domain/status";
import { Link } from "react-router";
import { TYPE_LABEL, useRequest, type RequestSummary, reqTitle } from "@/api/requests";
import { RELATION_LABEL } from "@/api/account";
import { kstDate, kstDay, useCalendar, useChecking, type CalendarItem } from "@/api/staff";
import { useKstToday } from "@/lib/kstToday";
import { nameI, noMd } from "@/domain/notes";
import { term } from "@/domain/wording";
import { Ic } from "./ParentV2Layout";
import { consultStart, isOpen, useChild, useTodayRequests, when } from "./data";
import { BState } from "./BState";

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

/** 지금 상태 하나. 서버 표시 이름에 "확인함 · 선생님이 마무리하고 있어요"처럼 둘이 겹치면 앞의 상태만 쓴다 */
const statusText = (r: RequestSummary, label?: string) => label ?? term(statusKind(r) === "me" ? r.next_action! : r.status_label).split(" · ")[0];

/** 상태 표시. 12/22 성주 C안: 칩은 보호자 차례일 때만, 나머지는 회색 글자 한 줄(목록이 어지럽지 않게) */
export function StatusChip({ r, label }: { r: RequestSummary; label?: string }) {
  const k = statusKind(r);
  const text = statusText(r, label);
  if (k !== "me") return <span className={`rstat ${k}`}>{text}</span>;
  return <span className={`stc ${k}`}>{KIND_IC[k]}{text}</span>;
}

const TYPE_IC: Record<string, keyof typeof Ic> = { inquiry: "tInquiry", consultation: "tConsult", complaint: "tComplaint", medication: "tMed", pickup: "tPickup" };
export const typeIcon = (type: string) => Ic[TYPE_IC[type] ?? "tInquiry"];

/* 긴 이름은 글자 수로 줄인다. 폭으로만 줄이면 말줄임표와 점 사이가 벌어진다 */
const shortName = (n: string) => ([...n].length > 6 ? `${[...n].slice(0, 5).join("")}…` : n);

/** 누구의 요청인지(12/25). 아이가 둘 이상일 때만, 서버가 준 이름 그대로. 이름이 없으면 쓰지 않는다 */
export function KidName({ r }: { r: RequestSummary }) {
  const { kids } = useChild();
  return kids.length > 1 && r.child_name ? <span className="rkid"><span title={r.child_name}>{shortName(r.child_name)}</span> ·</span> : null;
}

/** 상담 카드·방 제목 앞에 붙이는 아이 이름. 형제의 상담을 잘못 바꾸거나 취소하지 않게 아이가 둘 이상일 때만 붙인다 */
export function useKidPrefix() {
  const { kids } = useChild();
  return (name?: string | null) => (kids.length > 1 && name ? `${shortName(name)} · ` : "");
}

const CONSULT_MODE: Record<string, string> = { in_person: "대면", video: "화상" };

/** 상담 한 줄: 확정·완료된 상담은 처리한 때가 아니라 상담 시각과 방식(대면/화상)을 보여 준다 */
export function ConsultLine({ start, over, showWhen, ...p }: Parameters<typeof ReqLine>[0] & { start: string | null; over: boolean }) {
  const at = start ?? consultStart(p.r);
  const fixed = p.r.status === "sent_or_booked" || p.r.status === "completed";
  const mode = p.r.consult_mode ? CONSULT_MODE[p.r.consult_mode] : null;
  const time = fixed ? (at ? when(at) : null) : (showWhen ? when(p.r.updated_at) : null);
  const note = [time, mode].filter(Boolean).join(" · ") || undefined;
  return <ReqLine {...p} showWhen={false} note={note} label={over ? "지난 상담" : undefined} />;
}

/** '내 요청' 화면의 줄(12/28 성주: 이 화면만 12/25 전 모양 유지): 상태와 시각이 윗줄, 제목이 아랫줄. ReqLine에 tab을 주면 이 모양이다 */
function TabLine({ r, to, showWhen, note, label, sel, onPick }: { r: RequestSummary; to?: string; showWhen: boolean; note?: string; label?: string; sel?: boolean; onPick?: (e: React.MouseEvent) => void }) {
  const me = statusKind(r) === "me";
  return (
    <Link className={`rrow${sel ? " picked" : ""}`} to={to ?? `/parent/requests/${r.id}`} onClick={onPick} aria-current={sel ? "true" : undefined}>
      <span className={`ric${me ? " act" : ""}`} aria-hidden="true">{typeIcon(r.type)}</span>
      <span className="rmain">
        {me ? (
          <>
            <span className="rmeta"><KidName r={r} /><StatusChip r={r} /></span>
            <b>{noMd(reqTitle(r.title) ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b>
            {showWhen && <span className="rwhen">{when(r.updated_at)}</span>}
          </>
        ) : (
          <>
            <span className="rmeta"><KidName r={r} /><StatusChip r={r} label={label} />{showWhen && <span className="rwhen">· {when(r.updated_at)}</span>}{note && <span className="rwhen">· {note}</span>}</span>
            <b>{noMd(reqTitle(r.title) ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b>
          </>
        )}
      </span>
      {Ic.chev}
    </Link>
  );
}

/** 요청 한 줄(12/25, 선생님 화면과 같은 모양): 윗줄 작은 글자에 누구·종류·시각, 아랫줄 굵게 무슨 일(두 줄까지), 오른쪽에 상태 하나.
    상태 글이 길면 오른쪽 칸 안에서 줄을 바꾼다. 자르지 않는다.
    calm(12/28 성주): 제목이 이미 "할 일"인 목록에서는 "시간을 골라 주세요" 같은 안내를 눈에 보이지 않게 둔다. 안내는 들어간 화면이 한다 */
export function ReqLine({ r, to, showWhen = true, note, label, title, sel, onPick, tab, calm }: { r: RequestSummary; to?: string; showWhen?: boolean; note?: string; label?: string; title?: string; sel?: boolean; onPick?: (e: React.MouseEvent) => void; tab?: boolean; calm?: boolean }) {
  if (tab) return <TabLine r={r} to={to} showWhen={showWhen} note={note} label={label} sel={sel} onPick={onPick} />;
  const kind = statusKind(r);
  const type = TYPE_LABEL[r.type] ?? "";
  const at = note ?? (showWhen ? when(r.updated_at) : null);
  return (
    <Link className={`rrow r5${sel ? " picked" : ""}`} to={to ?? `/parent/requests/${r.id}`} onClick={onPick} aria-current={sel ? "true" : undefined}>
      <span className={`ric${kind === "me" ? " act" : ""}`} aria-hidden="true">{typeIcon(r.type)}</span>
      <span className="rmain">
        <span className="rtop"><KidName r={r} /><span>{[type, at].filter(Boolean).join(" · ")}</span></span>
        <b>{title ?? noMd(reqTitle(r.title) ?? `${type} 요청`)}</b>
      </span>
      <span className={calm && kind === "me" ? "sr-only" : `rside${kind === "me" ? " me" : ""}`}>{statusText(r, label)}</span>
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

/** 오늘 확인할 일: 오늘 하원·투약 칸 + 보호자 차례인 요청(같은 일은 한 줄로 묶음). 홈과 웹 오른쪽 칸이 같이 쓴다.
    note는 홈의 알림장 칸. 확인할 요청이 '없어요'·'아직'만 있는 칸보다 아래로 내려가지 않게 같이 놓는다(12/29 #740) */
export function TodayTodo({ className = "", rail = false, note, noted = true, afterNote }: { className?: string; rail?: boolean; note?: ReactNode; noted?: boolean; afterNote?: ReactNode }) {
  const { actNow: all, items: everyone, reqs } = useTodayRequests();
  const today = useKstToday();
  /* 아이가 둘 이상이면 고른 아이의 투약·하원만(서버가 12/24부터 child_id를 준다). 값이 없는 옛 요청은 그대로 둔다 */
  const { child, kids } = useChild();
  const many = kids.length > 1;
  const items = many && child ? everyone.filter((r) => !r.child_id || r.child_id === child.id) : everyone;
  const careTitle = many && child ? `오늘 ${nameI(child.display_name)} 하원·투약` : "오늘 하원·투약";
  const acts = all.filter((r) => r.type !== "medication" && r.type !== "pickup");
  const careOf = (type: "pickup" | "medication") => {
    /* 12/24 오늘 할 일만(care_date). care_date가 없는 옛 응답은 지금처럼 센다 */
    /* 선생님이 돌려보낸 것(반려)은 끝난 것처럼 지우지 않고 까닭과 함께 남긴다. 보호자가 취소한 것만 뺀다 */
    const returned = (r: RequestSummary) => r.status === "rejected" && !isCancelled(r);
    const list = items.filter((r) => r.type === type && r.care_date !== null && (!ENDED.has(r.status) || returned(r)) && (r.care_date ? r.care_date === today : r.status !== "completed" || kstDay(r.updated_at) === today));
    /* 끝난 것은 아직 할 일이 남았을 때만 뺀다. 돌려보낸 것만 있으면 오늘 먹인 투약·끝난 하원도 같이 보인다 */
    return list.some(isOpen) ? list.filter((r) => r.status !== "completed") : list;
  };
  const groups = new Map<string, RequestSummary[]>();
  /* 형제가 있으면 아이별로 묶는다: 한 줄에 두 아이 일이 섞이지 않게 */
  for (const r of acts) { const k = `${r.type}|${r.next_action}|${many ? r.child_id ?? r.child_name ?? "" : ""}`; groups.set(k, [...(groups.get(k) ?? []), r]); }
  const id = rail ? "todo-rail" : "todo-home";
  /* #681 태웅님 2번: 요청을 못 불러오면 칸을 말없이 지우지 않고 다시 불러오기를 보여 준다 */
  if ((reqs.isError && !reqs.data) || (reqs.isPending && reqs.failureCount > 0)) {
    const error = <section className={`grp h-care ${className}`} aria-labelledby={id}>
      <h2 className="sec" id={id}>오늘 하원·투약</h2>
      <BState face="sorry"><h3>확인할 일을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></BState>
    </section>;
    return afterNote ? <div className="home-columns"><div className="home-note-flow">{note}{afterNote}</div><div className="home-action-flow">{error}</div></div> : <>{note}{error}</>;
  }
  /* 12/23 성주 A안: 하원·투약 두 칸은 요청이 없어도 늘 보인다. 없으면 그 칸에서 바로 부탁한다 */
  const cares = (["pickup", "medication"] as const).map((type) => ({ type, reqs: careOf(type) }));
  const care = (
    <section className={`grp h-care ${className}`} aria-labelledby={id}>
      <h2 className="sec" id={id}>{careTitle}</h2>
      <div className={`tiles care${rail ? " stack" : ""}`}>{cares.map((c) => <CareTile key={c.type} {...c} />)}</div>
    </section>
  );
  const asks = groups.size > 0 ? (
    <section className={`grp h-req ${className}`} aria-labelledby={`${id}-req`}>
      <h2 className="sec" id={`${id}-req`}>확인할 요청</h2>
      <div className="card rlist">{[...groups.values()].map((rs) => <TodoRow key={rs[0].id} rs={rs} />)}</div>
    </section>
  ) : !rail && <section className={`grp h-req h-req-empty-wide ${className}`} aria-labelledby={`${id}-req`}>
    <h2 className="sec" id={`${id}-req`}>확인할 요청</h2>
    <div className="card h-req-empty">오늘 확인할 요청이 없어요.</div>
  </section>;
  if (afterNote) return <div className={`home-columns${noted ? " has-note" : " no-note"}${cares.some((c) => c.reqs.length) ? " has-care" : " no-care"}`}>
    <div className="home-note-flow">{note}{afterNote}</div>
    <div className="home-action-flow">{asks}{care}</div>
  </div>;
  const rows: [string, ReactNode][] = [["note", note], ["care", care]];
  rows.splice(!noted ? 0 : cares.every((c) => !c.reqs.length) ? 1 : 2, 0, ["asks", asks]);
  return <>{everyone.some(isReading) && <section className="grp"><RequestReading /></section>}{rows.map(([k, row]) => <Fragment key={k}>{row}</Fragment>)}</>;
}

/** 할 일 한 줄. 여러 건이면 'N건'으로 묶고 주인 화면으로 보낸다 */
function TodoRow({ rs }: { rs: RequestSummary[] }) {
  const r = rs[0];
  const many = rs.length > 1;
  const to = !many ? `/parent/requests/${r.id}` : r.type === "consultation" ? "/parent/consultations" : "/parent/requests";
  return <ReqLine r={r} to={to} title={many ? `${TYPE_LABEL[r.type] ?? "요청"} ${rs.length}건` : undefined} showWhen={!many} calm />;
}

/** 오늘 하원·투약 칸: 보호자가 쓴 내용 그대로와 상태. 없으면 '없어요'와 바로 쓰는 버튼(묻고 전하기의 보내기 전 확인 칸이 바로 열린다) */
function CareTile({ type, reqs }: { type: "pickup" | "medication"; reqs: RequestSummary[] }) {
  const label = type === "pickup" ? "하원" : "투약";
  return (
    <section className={`card tile${reqs.length ? "" : " empty"}`}>
      <span className="tile-h"><span className={`ric${reqs.length ? " act" : ""}`} aria-hidden="true">{type === "pickup" ? Ic.tPickup : Ic.tMed}</span><b>{label}</b></span>
      {reqs.length ? (
        <>
          {/* 칸 높이를 맞추려고 두 건까지만. 더 있으면 투약·귀가 기록에서 본다 */}
          <div className="tile-lines">{reqs.slice(0, 2).map((r) => <CareLine key={r.id} type={type} r={r} />)}</div>
          {reqs.length > 2 && <Link className="tile-more" to="/parent/all/care-history">{label} {reqs.length - 2}건 더 보기</Link>}
        </>
      ) : (
        <>
          <p className="tile-none">오늘 {label} 요청이 없어요</p>
          <Link className="tile-add" to={`/parent/buddy?type=${type}&form=1`}>{Ic.plus}{type === "pickup" ? "하원 알리기" : "투약 부탁하기"}</Link>
        </>
      )}
    </section>
  );
}
function CareLine({ type, r }: { type: "pickup" | "medication"; r: RequestSummary }) {
  const detail = useRequest(r.id).data;
  const current = detail?.request ?? r;
  const care = detail?.care;
  /* 시간은 보호자가 쓴 그대로("점심 먹고" 같은 글도 있다). 시:분:초면 시:분까지만 */
  const t = (v?: string | null) => (v ? (/^\d{2}:\d{2}/.test(v) ? v.slice(0, 5) : v) : null);
  const main = type === "pickup" ? care?.pickup_name || rel(care?.pickup_relation) : care?.medication_name;
  const sub = detail?.rejection ? `선생님 말: ${detail.rejection.reason_text}`
    : (type === "pickup" ? [t(care?.pickup_time), care?.pickup_name ? rel(care?.pickup_relation) : null] : [t(care?.medication_time), care?.medication_dose]).filter(Boolean).join(" · ");
  return (
    <Link className={`tile-line${statusKind(current) === "me" ? " act" : ""}`} to={`/parent/requests/${r.id}`}>
      <b>{main || reqTitle(r.title) || `${TYPE_LABEL[r.type]} 요청`}</b>
      {sub && <span>{sub}</span>}
      <StatusChip r={current} />
    </Link>
  );
}

/** 웹 오른쪽 칸(1240px 이상): 확인할 일 + 다가오는 원 일정 3개 */
/* 12/23 원 일정 한 줄(원 일정 화면): 날짜(숫자·요일) · 제목 · 기간 · 남은 날 */
const WDK = (d: string) => "일월화수목금토"[new Date(`${d}T12:00:00Z`).getUTCDay()];
const dayDiff = (a: string, b: string) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 864e5);
function left(d: string, end?: string | null) {
  const t = kstDate(0), n = dayDiff(t, d);
  if (n <= 0 && end && end >= t && end !== d) return "진행 중";
  return n === 0 ? "오늘" : n === 1 ? "내일" : `${n}일 뒤`;
}
export function SchedRow({ e }: { e: CalendarItem }) {
  const range = e.end_date && e.end_date !== e.date;
  const l = left(e.date, e.end_date);
  return (
    <Link className="rrow pnote sev" to={`/parent/notice/${e.document_id}`} aria-label={`${e.title}, ${e.document_title} 원문 보기`}>
      <span className="pnote-d"><b>{Number(e.date.slice(8, 10))}</b><span>{WDK(e.date)}</span></span>
      <span className="sev-m">
        <b>{e.title}</b>
        {range && <span className="sev-s">{Number(e.end_date!.slice(5, 7))}월 {Number(e.end_date!.slice(8, 10))}일({WDK(e.end_date!)})까지 · {dayDiff(e.date, e.end_date!) + 1}일간</span>}
      </span>
      <span className={`sev-l${l === "오늘" || l === "진행 중" ? " now" : ""}`}>{l}</span>
    </Link>
  );
}

/** 원 이름표가 영어로 보이지 않게: mother·father 같은 값은 보호자 관계 이름으로 */
const rel = (r?: string) => (r ? (RELATION_LABEL as Record<string, string>)[r] ?? r : r);

export function WebRail() {
  const cal = useCalendar(kstDate(0), kstDate(30));
  const soon = (cal.data ?? []).slice(0, 3);
  return (
    <aside className="rail" aria-label="확인할 일과 원 일정">
      <TodayTodo rail />
      <section className="grp" aria-labelledby="rail-cal">
        <div className="between"><h2 className="sec" id="rail-cal">원 일정</h2><Link className="more" to="/parent/schedule">모두 보기</Link></div>
        <Checking from={kstDate(0)} to={kstDate(30)} />
        {soon.length ? (
          <div className="card rlist">
            {soon.map((e) => <EventRow key={`${e.date}-${e.title}`} e={e} />)}
          </div>
        ) : <p className="rail-none">{cal.isPending ? "불러오는 중이에요" : cal.isError ? "일정을 불러오지 못했어요" : "앞으로 30일 안에 잡힌 일정이 없어요"}</p>}
      </section>
    </aside>
  );
}

/** 날짜가 엇갈려 원에서 확인 중인 행사. 어느 날도 보이지 않고 이름만 알린다 */
export function Checking({ from, to }: { from: string; to: string }) {
  return <>{useChecking(from, to).map((e) => <p key={e.id} className="card small" role="status"><b>{e.title}</b>: 원에서 날짜를 확인하고 있어요</p>)}</>;
}

const WD = (d: string) => "일월화수목금토"[new Date(`${d}T12:00:00Z`).getUTCDay()];
const mdk = (d: string) => `${Number(d.slice(5, 7))}월 ${Number(d.slice(8, 10))}일`;

/** 원 일정 한 줄: 날짜, 기간(끝나는 날), 어느 통신문에서 왔는지 */
export function EventRow({ e }: { e: CalendarItem }) {
  const today = kstDate(0);
  const range = e.end_date && e.end_date !== e.date;
  const when = e.date === today ? "오늘" : `${WD(e.date)}요일`;
  const span = range ? `${mdk(e.date)}(${WD(e.date)}) ~ ${mdk(e.end_date!)}(${WD(e.end_date!)})` : when;
  const titles = e.sources?.length ? e.sources.map((x) => x.document_title) : [e.document_title];
  const from = titles[0];
  const others = titles.length - 1;
  return (
    <Link className="rrow ev" to={`/parent/notice/${e.document_id}`} aria-label={`${e.title}, ${e.document_title} 원문 보기`}>
      <span className="sdate"><b>{Number(e.date.slice(8, 10))}</b><span>{Number(e.date.slice(5, 7))}월</span></span>
      <span className="rmain">
        <b>{e.title}</b>
        <span className={`rst${e.date === today ? " act" : ""}`}>{span}</span>
        {from && <span className="ev-src">{from}{others ? ` 외 ${others}건` : ""}에서</span>}
      </span>
    </Link>
  );
}
