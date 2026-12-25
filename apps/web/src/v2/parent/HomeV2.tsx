/* 학부모 v2 · 우리 아이. 캔버스 P1(아침·버스) · P2(바쁜 오후·상담) · P3(조용한 저녁·알림장) 형태 그대로.
   12/22 성주: 홈은 아이에 대해 확인할 것 위주. 원 일정·원 소식은 전체로.
   위에서부터: 지금 한 가지(상담 직전 > 버스 운행) → 확인할 일(요청 할 일 + 오늘 투약·귀가) → 오늘(알림장·사진) */
import { useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import { useNotifications } from "@/api/notifications";
import { useAlbum, usePosts } from "@/api/feed";
import { useSession } from "@/app/session";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Buddy, MainLogo } from "@/components/Brand";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { dateLabel, nameI, noMd, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { HomeSchedule, TodayTodo } from "./Todo";
import { hm, noteItem, useBus, useChild, useTodayBooking, useTodayRequests } from "./data";
import { BState } from "./BState";

export default function HomeV2() {
  const { me, today, kids, child, note, pick } = useChild();
  const { reqs, consult } = useTodayRequests();
  const booking = useTodayBooking(consult?.id, true);
  const bus = useBus(child?.id);
  const unread = (useNotifications().data?.items ?? []).some((n) => !n.read_at);
  const lane = child ? { kind: "class" as const, id: child.classroom_id } : undefined;
  const album = useAlbum(lane, child?.id);
  /* 내가 올린 사진은 피드에만(12/24 QA): '선생님이 올렸어요' 줄에서 뺀다 */
  const { user } = useSession();
  const posts = usePosts(lane);
  const mine = new Set((posts.data ?? []).filter((p) => p.author_id === user?.id).map((p) => p.id));
  const photosToday = (album.data ?? []).filter((p) => kstDay(p.created_at) === kstDate(0) && !mine.has(p.post_id));
  const room = child?.classroom_name ?? undefined;

  const busOn = bus.data?.running ? bus.data : null;
  const soon = booking && booking.left <= 60 ? booking : null;
  /* #681 2번: 요청 목록이 실패해도 홈 전체가 로딩에 묶이지 않게, 첫 시도 중일 때만 기다린다(실패 안내는 오늘 확인할 일 칸에서) */
  const loading = me.isPending || today.isPending || (reqs.isPending && reqs.failureCount === 0);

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

      <main className="body home-grid">
        {loading ? <><div className="skel" /><div className="skel" style={{ height: 80 }} /></> : me.isError || today.isError ? (
          <BState face="sorry"><h3>오늘 소식을 불러오지 못했어요</h3><p className="muted">연결을 확인하고 다시 불러와 주세요.</p><button type="button" className="btn ghost" onClick={() => { me.refetch(); today.refetch(); }}>다시 불러오기</button></BState>
        ) : (
          <>
            {soon ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>{hm(soon.booking.period.start)} 상담 · {soon.ended ? "상담을 마쳤어요" : soon.left > 0 ? `${soon.left}분 남았어요` : "지금 시간이에요"}</p>
                <h3>{soon.title ?? "선생님과 상담"}</h3>
                <div className="row">
                  <Link className="btn primary" to={`/parent/requests/${soon.requestId}`}>{Ic.video}상담 보기</Link>
                  {soon.booking.mode !== "video" && soon.booking.room && <p style={{ fontSize: 12.5 }}>{soon.booking.room}</p>}
                </div>
              </section>
            ) : busOn && !SHOW_OPTIONAL_FEATURES ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>지금 · {busOn.status === "arrived" ? "버스 도착" : "통학버스"}</p>
                <h3>{busOn.status === "arrived" ? "버스가 우리 정류장에 왔어요" : busOn.status === "awaiting_position" ? "버스 위치를 받고 있어요" : "버스가 오고 있어요"}</h3>
                {busOn.status !== "arrived" && busOn.status !== "awaiting_position" && <p>우리 정류장까지 {busOn.remaining_stop_count}곳 남았어요.{busOn.estimated_arrival_at ? ` ${hm(busOn.estimated_arrival_at)} 도착 예정이에요.` : ""}</p>}
                {busOn.status === "stale" && <p>위치가 잠시 늦게 들어오고 있어요.</p>}
                <Link className="btn light" to="/parent/bus" style={{ alignSelf: "flex-start" }}>{Ic.bus}버스 위치 보기</Link>
              </section>
            ) : null}


            <section className="grp h-note">
              <h2 className="sec">오늘 알림장</h2>
              {note ? <TodayNote note={note} /> : (
                <div className="card" style={{ flexDirection: "row", alignItems: "center", gap: 14 }}>
                  <Buddy face="waiting" className="size-16 shrink-0" />
                  <div style={{ minWidth: 0 }}><h3>아직 오늘 알림장이 오지 않았어요</h3><p className="muted">선생님이 보내면 여기에 바로 보여요.</p></div>
                </div>
              )}
            </section>

            {/* 12/23 성주: 웹 홈은 오른쪽 칸 없이 홈 내용을 가로로 펼친다(분할은 요청 탭만) */}
            <TodayTodo className="home-todo" />
            <HomeSchedule />

            {/* 통학버스는 운행 중일 때만(12/22 성주). 운행 전에는 칸을 띄우지 않는다 */}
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

/** 통학버스: 운행 중일 때만 띄운다 */
function BusCard({ b }: { b: NonNullable<ReturnType<typeof useBus>["data"]> }) {
  const st = !b.running ? "운행 전" : b.status === "arrived" ? "도착" : b.status === "stale" ? "위치 확인 중" : "운행 중";
  return (
    <Link className="card bus" to="/parent/bus" aria-label={`통학버스 ${st}`}>
      <span className="tile-h"><span className="ric" aria-hidden="true">{Ic.bus}</span><b>통학버스</b><span className={`bus-st${b.running ? " on" : ""}`}>{st}</span></span>
      <span className={`bus-bar${b.running ? " on" : ""}`} aria-hidden="true"><i /><span /><i /></span>
      <span className="bus-foot"><span>{!b.running ? "운행이 시작되면 위치를 보여 드려요" : b.status === "arrived" ? "우리 정류장에 도착했어요" : b.status === "awaiting_position" ? "버스 위치를 확인하고 있어요" : `우리 정류장까지 ${b.remaining_stop_count}곳`}</span><b>우리 정류장{b.running && b.status !== "arrived" && b.estimated_arrival_at ? ` · ${hm(b.estimated_arrival_at)}쯤` : ""}</b></span>
    </Link>
  );
}

const WD = "일월화수목금토";
/** 날짜(YYYY-MM-DD)가 속한 주의 월요일 */
const monday = (d: string) => { const t = new Date(`${d}T12:00:00Z`); t.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7)); return t; };
const mdk = (t: Date) => `${t.getUTCMonth() + 1}월 ${t.getUTCDate()}일`;
/** 최근 순 알림장을 주별로: 이번 주 · 지난주 · 그 전은 "12월 8일~12일" */
function weeks(notes: DailyNote[]) {
  const thisMon = monday(kstDate(0)).getTime();
  const out: { key: string; title: string; items: DailyNote[] }[] = [];
  for (const n of notes) {
    const m = monday(n.note_date);
    const key = m.toISOString().slice(0, 10);
    let w = out.find((x) => x.key === key);
    if (!w) {
      const fri = new Date(m); fri.setUTCDate(m.getUTCDate() + 4);
      const range = m.getUTCMonth() === fri.getUTCMonth() ? `${mdk(m)}~${fri.getUTCDate()}일` : `${mdk(m)}~${mdk(fri)}`;
      const ago = Math.round((thisMon - m.getTime()) / (7 * 864e5));
      w = { key, title: ago === 0 ? "이번 주" : ago === 1 ? `지난주 · ${range}` : range, items: [] };
      out.push(w);
    }
    w.items.push(n);
  }
  return out;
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
        <span>지난 알림장</span><span className="fold-r">{open && !loading ? <small>최근 2주 {notes.length}개</small> : null}<span className={open ? "chev up" : "chev"}>{Ic.chev}</span></span>
      </button>
      {open && (loading && !notes.length ? <div className="skel" style={{ height: 120 }} /> : notes.length ? (
        /* 12/23 성주 A안: 주별로 묶고, 줄은 날짜(숫자·요일) + 한 줄 내용으로 높이를 맞춘다. 달은 주 제목에서 한 번만 */
        weeks(notes).map((w) => (
          <div key={w.key} className="pweek">
            <p className="pweek-t">{w.title}</p>
            <div className="card rlist pnotes">
              {w.items.map((n) => (
                <Link key={n.id} className="rrow pnote" to={`/parent/notes/${n.note_date}`}>
                  <span className="pnote-d"><b>{Number(n.note_date.slice(8, 10))}</b><span>{WD[new Date(`${n.note_date}T12:00:00Z`).getUTCDay()]}</span></span>
                  <span className="pnote-t">{noMd(noteItem(n, "child") || noteItem(n, "day"))}{n.corrected_at && <em>고친 내용 있음</em>}{!!n.replies?.length && <em>답장 {n.replies.length}</em>}</span>
                  {Ic.chev}
                </Link>
              ))}
            </div>
          </div>
        ))
      ) : (
        <p className="small" style={{ textAlign: "center", margin: 0 }}>{failed ? "지난 알림장을 다 불러오지 못했어요. 잠시 뒤 다시 펼쳐 주세요." : `최근 ${PAST_DAYS}일 동안 받은 알림장이 없어요.`}</p>
      ))}
    </section>
  );
}
