/* 학부모 v2 · 우리 아이. 캔버스 P1(아침·버스) · P2(바쁜 오후·상담) · P3(조용한 저녁·알림장) 형태 그대로.
   위에서부터: 지금 한 가지(상담 직전 > 버스 운행) → 할 일 n → 오늘(알림장·사진) → 선생님과 나(투약·귀가) */
import { Link } from "react-router";
import { useSession } from "@/app/session";
import { useNotifications } from "@/api/notifications";
import { useAlbum } from "@/api/feed";
import { TYPE_LABEL, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { dateLabel, noMd, type DailyNote } from "@/domain/notes";
import { term } from "@/domain/wording";
import { Av, Fab, Ic } from "./ParentV2Layout";
import { hm, md, noteItem, useBus, useChild, useNotesOn, useTodayBooking, useTodayRequests } from "./data";

export default function HomeV2() {
  const { user } = useSession();
  const { me, today, kids, child, note, pick } = useChild();
  const { reqs, actNow, items, consult } = useTodayRequests();
  const booking = useTodayBooking(consult?.id);
  const bus = useBus(child?.id);
  const yesterday = useNotesOn(kstDate(-1), !today.isPending && !note);
  const unread = (useNotifications().data?.items ?? []).some((n) => !n.read_at);
  const album = useAlbum(child ? { kind: "class", id: child.classroom_id } : undefined, child?.id);
  const photosToday = (album.data ?? []).filter((p) => kstDay(p.created_at) === kstDate(0));
  const room = user?.classrooms?.find((c) => c.id === child?.classroom_id)?.name;

  const busOn = bus.data?.running ? bus.data : null;
  const soon = booking && booking.left <= 60 ? booking : null;
  /* 선생님과 나: 오늘 오간 투약·귀가 */
  const care = items.filter((r) => (r.type === "medication" || r.type === "pickup") && r.status !== "rejected" && kstDay(r.updated_at) === kstDate(0));
  const old = !note ? yesterday.data?.find((n) => n.child_id === child?.id) : undefined;
  const loading = me.isPending || today.isPending || reqs.isPending;
  const quiet = !soon && !busOn && actNow.length === 0 && care.length === 0;

  return (
    <>
      <header className="top">
        <div className="row">
          <Av name={child?.display_name} />
          <div>
            <h1 className="ttl">{child?.display_name ?? "우리 아이"}</h1>
            <p className="sub">{[room, dateLabel(kstDate(0))].filter(Boolean).join(" · ")}</p>
          </div>
        </div>
        <Link className="iconbtn" to="/parent/notifications" aria-label={unread ? "알림, 새 알림 있음" : "알림"}>{Ic.bell}{unread && <span className="dot" />}</Link>
      </header>
      {kids.length > 1 && (
        <div className="seg" role="group" aria-label="아이 고르기" style={{ padding: "0 20px 6px", maxWidth: 560, margin: "0 auto", width: "100%" }}>
          {kids.map((k) => <button key={k.id} type="button" className={child?.id === k.id ? "on" : ""} aria-pressed={child?.id === k.id} onClick={() => pick(k.id)}>{k.display_name}</button>)}
        </div>
      )}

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
            ) : busOn ? (
              <section className="now" aria-label="지금">
                <p className="when" style={{ margin: 0 }}>지금 · {busOn.status === "arrived" ? "버스 도착" : "등하원 버스"}</p>
                <h3>{busOn.status === "arrived" ? "버스가 우리 정류장에 왔어요" : busOn.status === "awaiting_position" ? "버스 위치를 받고 있어요" : "버스가 오고 있어요"}</h3>
                {busOn.status !== "arrived" && busOn.status !== "awaiting_position" && <p>우리 정류장까지 {busOn.remaining_stop_count}곳 남았어요.{busOn.estimated_arrival_at ? ` ${hm(busOn.estimated_arrival_at)} 도착 예정이에요.` : ""}</p>}
                {busOn.status === "stale" && <p>위치가 잠시 늦게 들어오고 있어요.</p>}
                <Link className="btn light" to="/parent/bus" style={{ alignSelf: "flex-start" }}>{Ic.bus}버스 위치 보기</Link>
              </section>
            ) : null}

            {actNow.length > 0 && <ActRow first={actNow[0]} count={actNow.length} other={!!(soon || busOn)} />}

            {note ? (
              <>
                <p className="sec">오늘 · {md(kstDate(0))}</p>
                <TodayNote note={note} />
              </>
            ) : null}
            {!note && old ? (
              <>
                <p className="sec">어제 · {md(kstDate(-1))}</p>
                <Link className="card" to={`/parent/notes/${old.note_date}`} style={{ textDecoration: "none", color: "inherit" }}>
                  {old.photos?.[0] && <AuthPhoto photo={old.photos[0]} alt={old.photos[0].caption || "알림장 사진"} className="photo full" fit="contain" />}
                  <div className="between"><h3>어제 알림장</h3></div>
                  <p className="muted">{noMd(noteItem(old, "child") || noteItem(old, "day"))}</p>
                </Link>
              </>
            ) : null}

            {photosToday.length > 0 && (
              <>
                {!note && <p className="sec">오늘 {child?.display_name}</p>}
                <Link className="card" to="/parent/album" style={{ textDecoration: "none", color: "inherit" }}>
                  <div className="between"><h3>선생님이 사진 {photosToday.length}장을 올렸어요</h3><span className="small">{hm(photosToday[0].created_at)}</span></div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 6 }}>
                    {photosToday.slice(0, 3).map((p) => <AuthPhoto key={p.id} photo={p} alt="오늘 사진" className="photo h84 whole" fit="contain" />)}
                  </div>
                </Link>
              </>
            )}

            {care.length > 0 && (
              <>
                <p className="sec">선생님과 나</p>
                {care.map((r) => <CareRow key={r.id} r={r} />)}
              </>
            )}

            {quiet && note && <p style={{ margin: "8px 4px 0", textAlign: "center", fontSize: 13.5, color: "var(--ink3)" }}>오늘은 더 확인할 게 없어요</p>}
          </>
        )}
      </main>
      <Fab to="/parent/buddy" label="요청하기" />
    </>
  );
}

/** P2 '다른 일 n': 지금 칸이 있으면 '다른 일', 없으면 '할 일' */
function ActRow({ first, count, other }: { first: RequestSummary; count: number; other: boolean }) {
  return (
    <Link className="morerow" to={count > 1 ? "/parent/requests" : `/parent/requests/${first.id}`}>
      <b>{other ? "다른 일" : "할 일"} {count}</b>
      <span>{term(first.next_action!)} · {TYPE_LABEL[first.type] ?? "요청"} {first.title ?? ""}</span>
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

/** P1·P2 '선생님과 나' 한 줄 */
function CareRow({ r }: { r: RequestSummary }) {
  const done = r.status === "completed";
  return (
    <Link className="card" to={`/parent/requests/${r.id}`} style={{ flexDirection: "row", alignItems: "center", gap: 12, textDecoration: "none", color: "inherit" }}>
      <Av size="sm" tone={r.type === "medication" ? "c2" : "c3"}>{done ? Ic.check : r.type === "medication" ? "약" : "귀"}</Av>
      <div style={{ flex: 1, minWidth: 0 }}>
        <p style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>{TYPE_LABEL[r.type]} · {r.title ?? "요청"}</p>
        <p className="small" style={{ margin: 0 }}>{term(r.status_label)} · {hm(r.updated_at)}</p>
      </div>
    </Link>
  );
}
