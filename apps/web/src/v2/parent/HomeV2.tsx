/* 학부모 v2 · 우리 아이. 캔버스 P1(아침·버스) · P2(바쁜 오후·상담) · P3(조용한 저녁·알림장) 형태 그대로.
   12/22 성주: 홈은 아이에 대해 확인할 것 위주. 원 일정·원 소식은 전체로.
   위에서부터: 지금 한 가지(상담 직전 > 버스 운행) → 확인할 일(요청 할 일 + 오늘 투약·귀가) → 오늘(알림장·사진) */
import { useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { useNotifications } from "@/api/notifications";
import { useAlbum } from "@/api/feed";
import { TYPE_LABEL, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Buddy, MainLogo } from "@/components/Brand";
import { useRequest } from "@/api/requests";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { dateLabel, nameI, noMd, type DailyNote } from "@/domain/notes";
import { term } from "@/domain/wording";
import { Ic } from "./ParentV2Layout";
import { hm, noteItem, useBus, useChild, useTodayBooking, useTodayRequests } from "./data";

export default function HomeV2() {
  const { user } = useSession();
  const { me, today, kids, child, note, pick } = useChild();
  const { reqs, actNow: allActions, items, consult } = useTodayRequests();
  /* 투약·귀가는 바로 아래 하원·투약 칸에서만 보여 준다. */
  const actNow = allActions.filter((item) => item.type !== "medication" && item.type !== "pickup");
  const booking = useTodayBooking(consult?.id);
  const bus = useBus(child?.id);
  const unread = (useNotifications().data?.items ?? []).some((n) => !n.read_at);
  const album = useAlbum(child ? { kind: "class", id: child.classroom_id } : undefined, child?.id);
  const photosToday = (album.data ?? []).filter((p) => kstDay(p.created_at) === kstDate(0));
  const room = user?.classrooms?.find((c) => c.id === child?.classroom_id)?.name;

  const busOn = bus.data?.running ? bus.data : null;
  const soon = booking && booking.left <= 60 ? booking : null;
  /* 선생님과 나: 오늘 오간 투약·귀가 */
  /* 오늘 하원·투약: 진행 중이면 모두, 없으면 오늘 끝난 것(팀 홈과 같은 규칙) */
  const careOf = (type: "pickup" | "medication") => {
    const all = items.filter((r) => r.type === type && r.status !== "rejected" && (r.status !== "completed" || kstDay(r.updated_at) === kstDate(0)));
    const active = all.filter((r) => r.status !== "completed");
    return active.length ? active : all;
  };
  const careKinds = (["pickup", "medication"] as const).filter((t) => careOf(t).length > 0);
  const loading = me.isPending || today.isPending || reqs.isPending;

  return (
    <>
      {/* 블루 머리: 팀 서버 학부모 홈과 같은 형태(디자인 시스템 7.8). 웹은 옆 메뉴에 로고가 있어 머리에서는 숨긴다 */}
      <header className="hero">
        <div className="hero-in">
          <div className="between">
            <span className="m-only"><MainLogo onBlue className="h-8" /></span>
            <Link className="hero-bell" to="/parent/notifications" aria-label={unread ? "알림, 새 알림 있음" : "알림"}>{Ic.bell}{unread && <span className="dot" />}</Link>
          </div>
          <h1>{child ? `${nameI(child.display_name)}의 오늘` : "오늘"}</h1>
          <p>{[room, dateLabel(kstDate(0))].filter(Boolean).join(" · ")}</p>
          {kids.length > 1 && (
            <div className="hero-kids" role="group" aria-label="아이 고르기">
              {kids.map((k) => <button key={k.id} type="button" className={child?.id === k.id ? "on" : ""} aria-pressed={child?.id === k.id} onClick={() => pick(k.id)}>{k.display_name}</button>)}
            </div>
          )}
        </div>
      </header>

      <main className="body">
        {loading ? <><div className="skel" /><div className="skel" style={{ height: 80 }} /></> : me.isError || today.isError ? (
          <div className="card"><h3>오늘 소식을 불러오지 못했어요</h3><p className="muted">연결을 확인하고 다시 불러와 주세요.</p><button type="button" className="btn ghost" onClick={() => { me.refetch(); today.refetch(); }}>다시 불러오기</button></div>
        ) : (
          <>
            {soon ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>{hm(soon.booking.period.start)} 상담 · {soon.left > 0 ? `${soon.left}분 남았어요` : "지금 시간이에요"}</p>
                <h3>{soon.title ?? "선생님과 상담"}</h3>
                <div className="row">
                  <Link className="btn primary" to={`/parent/requests/${soon.requestId}`}>{Ic.video}상담 보기</Link>
                  {soon.booking.room && <p style={{ fontSize: 12.5 }}>{soon.booking.room}</p>}
                </div>
              </section>
            ) : busOn && !SHOW_OPTIONAL_FEATURES ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>지금 · {busOn.status === "arrived" ? "버스 도착" : "등하원 버스"}</p>
                <h3>{busOn.status === "arrived" ? "버스가 우리 정류장에 왔어요" : busOn.status === "awaiting_position" ? "버스 위치를 받고 있어요" : "버스가 오고 있어요"}</h3>
                {busOn.status !== "arrived" && busOn.status !== "awaiting_position" && <p>우리 정류장까지 {busOn.remaining_stop_count}곳 남았어요.{busOn.estimated_arrival_at ? ` ${hm(busOn.estimated_arrival_at)} 도착 예정이에요.` : ""}</p>}
                {busOn.status === "stale" && <p>위치가 잠시 늦게 들어오고 있어요.</p>}
                <Link className="btn light" to="/parent/bus" style={{ alignSelf: "flex-start" }}>{Ic.bus}버스 위치 보기</Link>
              </section>
            ) : null}


            <section className="grp" aria-label="오늘 알림장">
              <p className="sec">오늘 알림장</p>
              {note ? <TodayNote note={note} /> : (
                <div className="card" style={{ flexDirection: "row", alignItems: "center", gap: 14 }}>
                  <Buddy face="waiting" className="size-16 shrink-0" />
                  <div style={{ minWidth: 0 }}><h3>아직 오늘 알림장이 오지 않았어요</h3><p className="muted">선생님이 보내면 여기에 바로 보여요.</p></div>
                </div>
              )}
            </section>

            {(careKinds.length > 0 || actNow.length > 0) && (
              <section className="grp" aria-label="오늘 확인할 일">
                <div className="between"><p className="sec">오늘 확인할 일</p>{actNow.length > 3 && <Link className="small" to="/parent/requests" style={{ textDecoration: "none" }}>모두 보기</Link>}</div>
                {/* 하원·투약은 오늘 요청이 있을 때만 칸을 띄운다(12/22 성주) */}
                {careKinds.length > 0 && <div className={`tiles n${careKinds.length}`}>{careKinds.map((t) => <CareTile key={t} type={t} reqs={careOf(t)} />)}</div>}
                {actNow.length > 0 && <div className="card rlist">{actNow.slice(0, 3).map((r) => <TodoRow key={r.id} r={r} />)}</div>}
              </section>
            )}

            {/* 하원 버스는 운행 중일 때만(12/22 성주). 운행 전에는 칸을 띄우지 않는다 */}
            {SHOW_OPTIONAL_FEATURES && busOn && <BusCard b={busOn} />}

            {photosToday.length > 0 && (
              <>
                <Link className="card" to="/parent/child" style={{ textDecoration: "none", color: "inherit" }}>
                  <div className="between"><h3>선생님이 사진 {photosToday.length}장을 올렸어요</h3><span className="small">{hm(photosToday[0].created_at)}</span></div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 6 }}>
                    {photosToday.slice(0, 3).map((p) => <AuthPhoto key={p.id} photo={p} alt="오늘 사진" className="photo h84 whole" fit="contain" />)}
                  </div>
                </Link>
              </>
            )}
            {!today.isPending && child && <PastNotes childId={child.id} />}


          </>
        )}
      </main>
    </>
  );
}

/** 확인할 일 한 줄: 보호자가 할 일이 있는 요청 */
function TodoRow({ r }: { r: RequestSummary }) {
  return (
    <Link className="rrow" to={`/parent/requests/${r.id}`}>
      <span className="ric act" aria-hidden="true">{Ic[r.type === "consultation" ? "tConsult" : r.type === "complaint" ? "tComplaint" : r.type === "medication" ? "tMed" : r.type === "pickup" ? "tPickup" : "tInquiry"]}</span>
      <span className="rmain"><span className="rst"><span className="act">{term(r.next_action!)}</span></span><b>{r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`}</b></span>
      {Ic.chev}
    </Link>
  );
}

/** P3 오늘 알림장 카드 */
function TodayNote({ note }: { note: DailyNote }) {
  const photo = note.photos?.[0];
  return (
    <Link className="card" to={`/parent/notes/${note.note_date}`} style={{ textDecoration: "none", color: "inherit", padding: 0, overflow: "hidden", gap: 0 }}>
      {photo && <AuthPhoto photo={photo} alt={photo.caption || "오늘의 대표 사진"} className="photo full flat" fit="contain" />}
      <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 8 }}>
        <div className="between"><h3>오늘 알림장이 왔어요</h3>{note.corrected_at ? <span className="pill ai">고친 내용 있음</span> : <span className="pill now">새 글</span>}</div>
        <p className="muted">{noMd(noteItem(note, "child") || noteItem(note, "day"))}</p>
        <p className="small">선생님 · {hm(note.sent_at)}</p>
      </div>
    </Link>
  );
}

/** 오늘 하원·투약 칸: 요청이 없으면 '오늘 요청 없음', 있으면 보호자가 쓴 내용 그대로와 상태 */
function CareTile({ type, reqs }: { type: "pickup" | "medication"; reqs: RequestSummary[] }) {
  return (
    <section className="card tile">
      <span className="tile-h"><span className="ric" aria-hidden="true">{type === "pickup" ? Ic.tPickup : Ic.tMed}</span><b>{type === "pickup" ? "하원" : "투약"}</b></span>
      {reqs.length ? <div className="tile-lines">{reqs.map((r) => <CareLine key={r.id} type={type} r={r} />)}</div> : <p className="tile-none">오늘 요청 없음</p>}
    </section>
  );
}
function CareLine({ type, r }: { type: "pickup" | "medication"; r: RequestSummary }) {
  const care = useRequest(r.id).data?.care;
  /* 시간은 보호자가 쓴 그대로("점심 먹고" 같은 글도 있다). 시:분:초면 시:분까지만 */
  const t = (v?: string | null) => (v ? (/^\d{2}:\d{2}/.test(v) ? v.slice(0, 5) : v) : null);
  const main = type === "pickup" ? care?.pickup_name || care?.pickup_relation : care?.medication_name;
  const sub = [type === "pickup" ? t(care?.pickup_time) : t(care?.medication_time), type === "pickup" && care?.pickup_name ? care?.pickup_relation : null].filter(Boolean).join(" · ");
  const done = r.status === "completed";
  return (
    <Link className={`tile-line${!done && r.next_action ? " act" : ""}`} to={`/parent/requests/${r.id}`}>
      <b>{main || r.title || `${TYPE_LABEL[r.type]} 요청`}</b>
      {sub && <span>{sub}</span>}
      <em className={done ? "done" : r.next_action ? "act" : ""}>{term(r.next_action ?? r.status_label)}</em>
    </Link>
  );
}

/** 하원 버스: 운행 중일 때만 띄운다 */
function BusCard({ b }: { b: NonNullable<ReturnType<typeof useBus>["data"]> }) {
  const st = !b.running ? "운행 전" : b.status === "arrived" ? "도착" : b.status === "stale" ? "위치 확인 중" : "운행 중";
  return (
    <Link className="card bus" to="/parent/bus" aria-label={`하원 버스 ${st}`}>
      <span className="tile-h"><span className="ric" aria-hidden="true">{Ic.bus}</span><b>하원 버스</b><span className={`bus-st${b.running ? " on" : ""}`}>{st}</span></span>
      <span className={`bus-bar${b.running ? " on" : ""}`} aria-hidden="true"><i /><span /><i /></span>
      <span className="bus-foot"><span>{!b.running ? "운행이 시작되면 위치를 보여 드려요" : b.status === "arrived" ? "우리 정류장에 도착했어요" : b.status === "awaiting_position" ? "버스 위치를 확인하고 있어요" : `우리 정류장까지 ${b.remaining_stop_count}곳`}</span><b>우리 정류장{b.running && b.status !== "arrived" && b.estimated_arrival_at ? ` · ${hm(b.estimated_arrival_at)}쯤` : ""}</b></span>
    </Link>
  );
}

/** 지난 알림장: 최근 14일 받은 알림장을 날짜별 한 줄로. 항상 접어 두고 시작(12/22 성주) */
const PAST_DAYS = 14;
function PastNotes({ childId }: { childId: string }) {
  const [open, setOpen] = useState(false);
  /* 목록 API는 날짜를 꼭 받아서(date 없으면 422) 하루씩 묻는다. 접혀 있으면 묻지 않는다. 키는 useNotesOn과 같아 알림장 화면과 캐시를 나눈다 */
  const qs = useQueries({
    queries: Array.from({ length: PAST_DAYS }, (_, i) => kstDate(-(i + 1))).map((date) => ({
      queryKey: ["parent-notes", date],
      queryFn: () => api<{ items: DailyNote[] }>(`/api/v1/daily-notes?date=${date}&size=20`).then((r) => r.items.filter((n) => n.sent_at)),
      enabled: open,
      staleTime: 5 * 60_000,
    })),
  });
  const notes = qs.map((q) => q.data?.find((n) => n.child_id === childId)).filter((n): n is DailyNote => !!n);
  const loading = open && qs.some((q) => q.isPending);
  const failed = open && qs.some((q) => q.isError);
  return (
    <section className="grp" aria-label="지난 알림장">
      <button type="button" className="fold" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span>지난 알림장{open && !loading ? ` ${notes.length}` : ""}</span><span className={open ? "chev up" : "chev"}>{Ic.chev}</span>
      </button>
      {open && (loading && !notes.length ? <div className="skel" style={{ height: 120 }} /> : notes.length ? (
        <div className="card rlist">
          {notes.map((n) => (
            <Link key={n.id} className="rrow" to={`/parent/notes/${n.note_date}`}>
              {n.photos?.[0] ? <AuthPhoto photo={n.photos[0]} alt="" className="photo nthumb" fit="cover" /> : <span className="sdate"><b>{Number(n.note_date.slice(8, 10))}</b><span>{Number(n.note_date.slice(5, 7))}월</span></span>}
              <span className="rmain">
                <span className="rst"><span>{"일월화수목금토"[new Date(`${n.note_date}T12:00:00Z`).getUTCDay()]}요일</span>{n.corrected_at ? " · 고친 내용 있음" : ""}</span>
                <span className="nline">{noMd(noteItem(n, "child") || noteItem(n, "day"))}</span>
              </span>
              {Ic.chev}
            </Link>
          ))}
        </div>
      ) : (
        <p className="small" style={{ textAlign: "center", margin: 0 }}>{failed ? "지난 알림장을 다 불러오지 못했어요. 잠시 뒤 다시 펼쳐 주세요." : `최근 ${PAST_DAYS}일 동안 받은 알림장이 없어요.`}</p>
      ))}
    </section>
  );
}
