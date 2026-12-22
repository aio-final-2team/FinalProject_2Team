/* 학부모 v2 · 앨범(P8)과 상담(P7). 캔버스 형태 그대로. 사진은 원본 비율이 다 보이게(12/22 성주). */
import { useState } from "react";
import { Link } from "react-router";
import { useAlbum, type Photo } from "@/api/feed";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI, noMd } from "@/domain/notes";
import { term } from "@/domain/wording";
import { GrowthVideoCard } from "@/features/feed/GrowthVideoCard";
import { useSession } from "@/app/session";
import { BackTop, Ic } from "./ParentV2Layout";
import { hm, md, useChild, useTodayBooking, useTodayRequests, when } from "./data";

type Tab = "mine" | "class" | "video";

/** 날짜별 사진 칸(원본 비율 그대로). 앨범 화면과 피드 '아이 사진' 탭이 같이 쓴다 */
export function PhotoDays({ photos, note }: { photos: Photo[]; note?: string }) {
  const days = new Map<string, Photo[]>();
  for (const p of photos) { const d = kstDay(p.created_at); days.set(d, [...(days.get(d) ?? []), p]); }
  const label = (d: string) => (d === kstDate(0) ? `오늘 · ${md(d)}` : d === kstDate(-1) ? `어제 · ${md(d)}` : md(d));
  if (!days.size) return <div className="card"><h3>아직 올라온 사진이 없어요</h3><p className="muted">선생님이 사진을 올리면 여기에 날짜별로 모여요.</p></div>;
  return (
    <>
      {[...days].map(([d, ps]) => (
        <section key={d} className="grp">
          <p className="sec">{label(d)}</p>
          <div className="g3">{ps.map((p) => <AuthPhoto key={p.id} photo={p} alt={`${md(d)} 사진`} className="photo sq whole" fit="contain" />)}</div>
        </section>
      ))}
      {note && <p className="small" style={{ margin: "0 4px" }}>{note}</p>}
    </>
  );
}

export function AlbumV2() {
  const { user } = useSession();
  const { child } = useChild();
  const [tab, setTab] = useState<Tab>("mine");
  const lane = child ? { kind: "class" as const, id: child.classroom_id } : undefined;
  const mine = useAlbum(lane, child?.id);
  const all = useAlbum(tab === "class" ? lane : undefined);
  const q = tab === "class" ? all : mine;
  const name = child ? nameI(child.display_name) : "우리 아이";
  const days = new Map<string, Photo[]>();
  for (const p of q.data ?? []) { const d = kstDay(p.created_at); days.set(d, [...(days.get(d) ?? []), p]); }
  const label = (d: string) => (d === kstDate(0) ? `오늘 · ${md(d)}` : d === kstDate(-1) ? `어제 · ${md(d)}` : md(d));

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}>
        <Link className="back" to="/parent/feed">{Ic.back}피드</Link>
        <h1 className="ttl">{name} 앨범</h1>
        <div className="seg" role="group" aria-label="앨범 보기">
          <button type="button" className={tab === "mine" ? "on" : ""} aria-pressed={tab === "mine"} onClick={() => setTab("mine")}>{name} 사진</button>
          <button type="button" className={tab === "class" ? "on" : ""} aria-pressed={tab === "class"} onClick={() => setTab("class")}>우리 반</button>
          {SHOW_OPTIONAL_FEATURES && <button type="button" className={tab === "video" ? "on" : ""} aria-pressed={tab === "video"} onClick={() => setTab("video")}>성장 영상</button>}
        </div>
      </header>
      <main className="body">
        {tab === "video" ? (child && <GrowthVideoCard childId={child.id} viewerId={user?.id} childName={name} />) : q.isPending ? <div className="skel" /> : q.isError ? (
          <div className="card"><h3>사진을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => q.refetch()}>다시 불러오기</button></div>
        ) : !days.size ? (
          <div className="card"><h3>아직 올라온 사진이 없어요</h3><p className="muted">선생님이 사진을 올리면 여기에 날짜별로 모여요.</p></div>
        ) : (
          <>
            {[...days].map(([d, ps]) => (
              <section key={d} className="grp">
                <p className="sec">{label(d)}</p>
                <div className="g3">{ps.map((p) => <AuthPhoto key={p.id} photo={p} alt={`${md(d)} 사진`} className="photo sq whole" fit="contain" />)}</div>
              </section>
            ))}
            {tab === "mine" && <p className="small" style={{ margin: "0 4px" }}>선생님이 {name} 얼굴을 확인한 사진만 여기에 모여요.</p>}
          </>
        )}
      </main>
    </>
  );
}

export function ConsultV2() {
  const { items, reqs, consult } = useTodayRequests();
  const today = useTodayBooking(consult?.id);
  const [more, setMore] = useState(false);
  const list = items.filter((r) => r.type === "consultation" && r.id !== today?.requestId);
  const open = list.filter((r) => r.status !== "completed" && r.status !== "rejected");
  const past = list.filter((r) => r.status === "completed" || r.status === "rejected");
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="상담" />
      <main className="body">
        {today && (
          <section className="now" aria-label="오늘 상담">
            <p className="when" style={{ margin: 0 }}>오늘 {hm(today.booking.period.start)}{today.booking.room ? ` · ${today.booking.room}` : ""}</p>
            <h3>{today.title ?? "선생님과 상담"}</h3>
            <p>{today.left > 0 ? `${today.left}분 남았어요.` : "지금 상담 시간이에요."}</p>
            <Link className="btn primary" to={`/parent/requests/${today.requestId}`} style={{ alignSelf: "flex-start" }}>{Ic.video}상담 보기</Link>
          </section>
        )}
        {reqs.isPending ? <div className="skel" /> : (
          <>
            {today && (
              <section className="card">
                <h3>들어가기 전에</h3>
                <div className="list">
                  <div className="li"><div className="grow"><p className="t">조용한 곳에서 이어폰을 써 주세요</p></div></div>
                  <div className="li"><div className="grow"><p className="t">시간이 되면 상담 화면에서 들어갈 수 있어요</p><p className="d">예약한 보호자와 선생님만 들어올 수 있어요</p></div></div>
                </div>
              </section>
            )}
            {open.length > 0 && (
              <>
                <p className="sec">진행 중 {open.length}건</p>
                <div className="card" style={{ padding: "4px 16px" }}>
                  <div className="list">
                    {open.map((r) => (
                      <Link key={r.id} className="li" to={`/parent/requests/${r.id}`} style={{ textDecoration: "none", color: "inherit" }}>
                        <div className="grow"><p className="t">{noMd(r.title ?? "상담 요청")}</p><p className="d" style={r.next_action ? { color: "var(--now-ink)", fontWeight: 600 } : undefined}>{term(r.next_action ?? r.status_label)} · {when(r.updated_at)}</p></div>
                        {Ic.chev}
                      </Link>
                    ))}
                  </div>
                </div>
              </>
            )}
            {!today && !open.length && <div className="card"><h3>진행 중인 상담이 없어요</h3><p className="muted">상담이 필요하면 유치온 친구에게 말해 주세요. 선생님이 시간을 골라 보내 드려요.</p></div>}
            {past.length > 0 && (more ? past.map((r) => (
              <Link key={r.id} className="card" to={`/parent/requests/${r.id}`} style={{ textDecoration: "none", color: "inherit" }}><h3>{r.title ?? "상담"}</h3><p className="small" style={{ margin: 0 }}>{term(r.status_label)} · {when(r.updated_at)}</p></Link>
            )) : <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 상담 {past.length}건</span>{Ic.chev}</button>)}
            <Link className="btn ghost wide" to="/parent/buddy?type=consultation">다른 상담 신청</Link>
          </>
        )}
      </main>
    </>
  );
}
