/* 학부모 v2 · 우리 아이. 캔버스 P1(아침·버스) · P2(바쁜 오후·상담) · P3(조용한 저녁·알림장) 형태 그대로.
   12/22 성주: 홈은 아이에 대해 확인할 것 위주. 원 일정·원 소식은 전체로.
   위에서부터: 통학버스(운행 중일 때만 카드) → 지금 한 가지(상담 직전) → 확인할 일(요청 할 일 + 오늘 투약·귀가) → 오늘(알림장·사진) */
import { useEffect, useState } from "react";
import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import { useNotifications } from "@/api/notifications";
import { useFamilyClassPhotos } from "@/api/classPhotos";
import { useKstToday } from "@/lib/kstToday";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Buddy, MainLogo } from "@/components/Brand";
import { dateLabel, nameI, noMd, type DailyNote } from "@/domain/notes";
import { Ic } from "./ParentV2Layout";
import { TodayTodo, useKidPrefix } from "./Todo";
import { hm, noteItem, useBus, useChild, useTodayBooking, useTodayRequests } from "./data";
import { BState } from "./BState";
import { KidPick } from "./KidPick";
import { teacherPhotosOn } from "./teacherPhotos";
import { BusCard } from "./BusLine";

export default function HomeV2() {
  const day = useKstToday();
  const { me, today, child, note } = useChild(true);
  const { reqs, consult } = useTodayRequests();
  const kid = useKidPrefix();
  const booking = useTodayBooking(consult?.id, true);
  const bus = useBus(child?.id);
  const unread = (useNotifications().data?.items ?? []).some((n) => !n.read_at);
  /* 선생님이 공개한 반 사진만(12/25 #757 리뷰). 반 피드 앨범은 보호자들이 올린 사진이라 여기 쓰지 않는다 */
  const photosToday = teacherPhotosOn(useFamilyClassPhotos().data, child?.classroom_id, day, child?.id);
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
          <p>{[room, dateLabel(day)].filter(Boolean).join(" · ")}</p>
          <KidPick hero />
        </div>
      </header>

      <main className="body home-grid">
        {busOn && <BusCard key={child?.id} b={busOn} />}
        {loading ? <><div className="skel" /><div className="skel" style={{ height: 80 }} /></> : (me.isError && !me.data) || (today.isError && !today.data) ? (
          <BState face="sorry"><h3>오늘 소식을 불러오지 못했어요</h3><p className="muted">연결을 확인하고 다시 불러와 주세요.</p><button type="button" className="btn ghost" onClick={() => { me.refetch(); today.refetch(); }}>다시 불러오기</button></BState>
        ) : (
          <>
            {soon ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>{kid(soon.childName)}{hm(soon.booking.period.start)} 상담 · {soon.ended ? "상담을 마쳤어요" : soon.left > 0 ? `${soon.left}분 남았어요` : "지금 시간이에요"}</p>
                <h3>{soon.title ?? "선생님과 상담"}</h3>
                <div className="row">
                  <Link className="btn primary" to={`/parent/requests/${soon.requestId}`}>{Ic.video}상담 보기</Link>
                  {soon.booking.mode !== "video" && soon.booking.room && <p style={{ fontSize: 12.5 }}>{soon.booking.room}</p>}
                </div>
              </section>
            ) : null}


            <TodayTodo className="home-todo" noted={!!note} note={
              <section className="grp h-note">
                <h2 className="sec">오늘 알림장</h2>
                {note ? <TodayNote note={note} /> : (
                  <div className="card h-wait">
                    <Buddy face="waiting" className="size-11 shrink-0" />
                    <div style={{ minWidth: 0 }}><h3>아직 도착하지 않았어요</h3><p className="muted">선생님이 보내면 여기에 바로 보여요.</p></div>
                  </div>
                )}
              </section>
            } afterNote={<div className="home-history">
              {photosToday.length > 0 && (
                <Link className="card" to="/parent/child" style={{ textDecoration: "none", color: "inherit" }}>
                  <h3>선생님이 사진 {photosToday.length}장을 올렸어요</h3>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 6 }}>
                    {photosToday.slice(0, 3).map((p) => <AuthPhoto key={p.id} photo={p} alt="오늘 사진" className="photo h84 whole" fit="contain" />)}
                  </div>
                </Link>
              )}
              {!today.isPending && child && <PastNotes childId={child.id} today={day} />}
            </div>} />
          </>
        )}
      </main>
    </>
  );
}

/** P3 오늘 알림장 카드 */
function TodayNote({ note }: { note: DailyNote }) {
  const photo = note.photos?.[0];
  const preview = noMd(noteItem(note, "child") || noteItem(note, "day")) || "알림장 내용 보기";
  return (
    <Link className="card today-note-card" to={`/parent/notes/${note.note_date}`}>
      {photo && <AuthPhoto photo={photo} alt={photo.caption || "오늘의 대표 사진"} className="photo today-note-thumb" fit="contain" />}
      <div className="today-note-copy">
        <h3>{preview}</h3>
        <div className="today-note-meta"><p className="small">선생님 · {hm(note.sent_at)}</p>{note.corrected_at && <span className="pill ai">고친 내용 있음</span>}</div>
      </div>
    </Link>
  );
}

const WD = "일월화수목금토";
/** 날짜(YYYY-MM-DD)가 속한 주의 월요일 */
const monday = (d: string) => { const t = new Date(`${d}T12:00:00Z`); t.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7)); return t; };
const mdk = (t: Date) => `${t.getUTCMonth() + 1}월 ${t.getUTCDate()}일`;
const prevDay = (d: string) => { const t = new Date(`${d}T12:00:00Z`); t.setUTCDate(t.getUTCDate() - 1); return t.toISOString().slice(0, 10); };
/** 최근 순 알림장을 주별로: 이번 주 · 지난주 · 그 전은 "12월 8일~12일" */
function weeks(notes: DailyNote[], today: string) {
  const thisMon = monday(today).getTime();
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

/** 지난 알림장: 최근 2주부터, 이전 기록이 있는 날로 건너뛰어 한 달씩 이어 읽는다. */
const PAST_DAYS = 14;
function PastNotes({ childId, today }: { childId: string; today: string }) {
  /* 웹 홈은 아래가 비지 않게 펼친 채로 시작한다(12/31 성주). 휴대폰은 접힌 채 그대로 */
  const [web] = useState(() => matchMedia("(min-width:1024px)").matches);
  const [open, setOpen] = useState(web);
  const qc = useQueryClient();
  const qs = useInfiniteQuery({
    queryKey: ["parent-notes", "history", childId, today],
    initialPageParam: { date: prevDay(today), days: PAST_DAYS },
    queryFn: async ({ pageParam: { date, days } }) => {
      const items: DailyNote[] = [];
      let result: { items: DailyNote[]; total: number; previous_note_dates: Record<string, string> };
      let page = 1;
      do {
        result = await api(`/api/v1/daily-notes?date=${date}&days=${days}&size=100&page=${page++}`);
        items.push(...result.items);
      } while (result.items.length && items.length < result.total);
      const sent = items.filter((n) => n.sent_at);
      /* 가족 전체를 날짜별로 채운다. 선택한 아이만 저장하면 형제의 알림장이 캐시에서 사라진다. */
      for (let back = 0; back < days; back++) {
        const day = new Date(`${date}T12:00:00Z`); day.setUTCDate(day.getUTCDate() - back);
        const key = day.toISOString().slice(0, 10);
        qc.setQueryData(["parent-notes", key], sent.filter((n) => n.note_date === key));
      }
      return { items: sent, previous: result.previous_note_dates?.[childId] };
    },
    getNextPageParam: (last) => last.previous ? { date: last.previous, days: 31 } : undefined,
    enabled: open,
    staleTime: 5 * 60_000,
  });
  const notes = (qs.data?.pages.flatMap((p) => p.items) ?? []).filter((n) => n.child_id === childId)
    .sort((a, b) => b.note_date.localeCompare(a.note_date));
  /* 방학처럼 최근 2주가 비었으면 웹에서는 마지막으로 받은 달까지 한 번 더 불러온다 */
  const { hasNextPage, isFetching, isError, fetchNextPage } = qs;
  const skipEmpty = web && open && !notes.length && hasNextPage && !isError && qs.data?.pages.length === 1;
  useEffect(() => { if (skipEmpty && !isFetching) void fetchNextPage(); }, [skipEmpty, isFetching, fetchNextPage]);
  const loading = open && (qs.isPending || skipEmpty);
  return (
    <section className="grp" aria-label="지난 알림장">
      <button type="button" className="fold" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span>지난 알림장</span><span className="fold-r">{open && notes.length ? <small>{(qs.data?.pages.length ?? 0) > 1 ? "불러온 알림장" : "최근 2주"} {notes.length}개</small> : null}<span className={open ? "chev up" : "chev"}>{Ic.chev}</span></span>
      </button>
      {open && (loading && !notes.length ? <div className="skel" style={{ height: 120 }} /> : notes.length ? (
        /* 12/23 성주 A안: 주별로 묶고, 줄은 날짜(숫자·요일) + 한 줄 내용으로 높이를 맞춘다. 달은 주 제목에서 한 번만 */
        weeks(notes, today).map((w) => (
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
      ) : !qs.isError ? (
        <p className="small" style={{ textAlign: "center", margin: 0 }}>{hasNextPage ? `최근 ${PAST_DAYS}일 동안 받은 알림장이 없어요.` : "지난 알림장이 아직 없어요."}</p>
      ) : null)}
      {open && !loading && (qs.isError ? <>
        <p className="small">지난 알림장을 다 불러오지 못했어요.</p>
        <button type="button" className="btn ghost" disabled={qs.isFetching} onClick={() => qs.isFetchNextPageError ? qs.fetchNextPage() : qs.refetch()}>다시 불러오기</button>
      </> : qs.hasNextPage ? (
        <button type="button" className="btn ghost" disabled={qs.isFetching} onClick={() => qs.fetchNextPage()}>{qs.isFetching ? "불러오는 중…" : "더 보기"}</button>
      ) : notes.length ? <p className="small" style={{ textAlign: "center", margin: 0 }}>더 지난 알림장은 없어요</p> : null)}
    </section>
  );
}
