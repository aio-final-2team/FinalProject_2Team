/* 학부모 v2 · 앨범(P8)과 상담(P7). 캔버스 형태 그대로. 사진은 원본 비율이 다 보이게(12/22 성주). */
import { useState } from "react";
import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { RequestDetail } from "@/api/requests";
import { useAlbum, type Photo } from "@/api/feed";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI, noMd } from "@/domain/notes";
import { GrowthVideoCard } from "@/features/feed/GrowthVideoCard";
import { useSession } from "@/app/session";
import { BackTop, Ic } from "./ParentV2Layout";
import { hm, md, useChild, useTodayBooking, useTodayRequests, when } from "./data";
import { homeCardUntil, untilLine } from "./consultTime";
import PhotoZoom from "./PhotoZoom";
import { ReqLine } from "./Todo";
import { BState } from "./BState";

type Tab = "mine" | "class" | "video";

/** 날짜별 사진 칸(원본 비율 그대로). 앨범 화면과 피드 '아이 사진' 탭이 같이 쓴다 */
export function PhotoDays({ photos, note }: { photos: Photo[]; note?: string }) {
  const [view, setView] = useState<string | null>(null);
  const days = new Map<string, Photo[]>();
  for (const p of photos) { const d = kstDay(p.created_at); days.set(d, [...(days.get(d) ?? []), p]); }
  const label = (d: string) => (d === kstDate(0) ? `오늘 · ${md(d)}` : d === kstDate(-1) ? `어제 · ${md(d)}` : md(d));
  if (!days.size) return <BState face="guide"><h3>아직 올라온 사진이 없어요</h3><p className="muted">선생님이 사진을 올리면 여기에 날짜별로 모여요.</p></BState>;
  return (
    <>
      {[...days].map(([d, ps]) => (
        <section key={d} className="grp">
          <p className="sec">{label(d)}</p>
          <div className="g3">{ps.map((p) => <button key={p.id} type="button" className="gcell" aria-label={`${md(d)} 사진 크게 보기`} onClick={() => setView(p.id)}><AuthPhoto photo={p} alt="" className="photo sq whole" fit="contain" /></button>)}</div>
        </section>
      ))}
      {view && <PhotoZoom photos={[...days.values()].flat()} start={[...days.values()].flat().findIndex((p) => p.id === view)} onClose={() => setView(null)} />}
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
  const [view, setView] = useState<string | null>(null);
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
          <BState face="sorry"><h3>사진을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => q.refetch()}>다시 불러오기</button></BState>
        ) : !days.size ? (
          <BState face="guide"><h3>아직 올라온 사진이 없어요</h3><p className="muted">선생님이 사진을 올리면 여기에 날짜별로 모여요.</p></BState>
        ) : (
          <>
            {[...days].map(([d, ps]) => (
              <section key={d} className="grp">
                <p className="sec">{label(d)}</p>
                <div className="g3">{ps.map((p) => <button key={p.id} type="button" className="gcell" aria-label={`${md(d)} 사진 크게 보기`} onClick={() => setView(p.id)}><AuthPhoto photo={p} alt="" className="photo sq whole" fit="contain" /></button>)}</div>
              </section>
            ))}
            {view && <PhotoZoom photos={[...days.values()].flat()} start={[...days.values()].flat().findIndex((p) => p.id === view)} onClose={() => setView(null)} />}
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
  const done = (r: (typeof list)[number]) => r.status === "completed" || r.status === "rejected" || r.status === "cancelled";
  const todo = list.filter((r) => !done(r) && !!r.next_action);
  const sent = list.filter((r) => !done(r) && !r.next_action && r.status === "sent_or_booked");
  /* 12/24 #740: 목록에는 잡힌 시각이 없어 확정된 것만 상세를 읽는다. 가까운 시각이 먼저, 시각이 지난 상담은 지난 상담으로 */
  const det = useQueries({ queries: sent.map((r) => ({ queryKey: ["request", r.id], queryFn: () => api<RequestDetail>(`/api/v1/requests/${r.id}`), staleTime: 30_000 })) });
  const slot = new Map(sent.map((r, i) => [r.id, det[i]?.data?.consultation?.booking]));
  const over = (id: string) => { const b = slot.get(id); return !!b && homeCardUntil(b) < Date.now(); };
  const start = (id: string) => slot.get(id)?.period.start ?? "9";
  const booked = sent.filter((r) => !over(r.id)).sort((a, b) => start(a.id).localeCompare(start(b.id)));
  const waiting = list.filter((r) => !done(r) && !r.next_action && r.status !== "sent_or_booked");
  const past = list.filter((r) => done(r) || over(r.id));
  /* 12/22 점검: 다른 화면과 같은 상태 칩 한 줄 */
  const rows = (rs: typeof list, to: (r: (typeof list)[number]) => string, showWhen = false) => <div className="card rlist">{rs.map((r) => <ReqLine key={r.id} r={r} to={to(r)} showWhen={showWhen} note={!showWhen && slot.get(r.id) ? when(slot.get(r.id)!.period.start) : undefined} />)}</div>;
  const toReq = (r: (typeof list)[number]) => `/parent/requests/${r.id}`;
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="상담" />
      <main className="body">
        {today && (
          <Link className="ctoday" to={`/parent/consultations/${today.requestId}/room`}>
            <span className="ctoday-when">오늘 {hm(today.booking.period.start)} ~ {hm(today.booking.period.end)}{today.booking.mode !== "video" && today.booking.room ? ` · ${today.booking.room}` : ""}</span>
            <b>{noMd(today.title ?? "선생님과 상담")}</b>
            <span>{today.left > 0 ? `${untilLine(today.left)} 뒤 시작해요` : "지금 상담 시간이에요"}</span>
            <span className="ctoday-go">들어가기 전에 확인하기</span>
          </Link>
        )}
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          /* #681 태웅님 2번: 못 불러왔을 때 "진행 중인 상담이 없어요"로 보이지 않게, 요청 화면과 같은 안내 */
          <BState face="sorry"><h3>상담을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></BState>
        ) : (
          <>
            {todo.length > 0 && <section className="grp" aria-labelledby="cs-todo"><h2 className="sec" id="cs-todo">할 일</h2>{rows(todo, toReq)}</section>}
            {booked.length > 0 && <section className="grp" aria-labelledby="cs-booked"><h2 className="sec" id="cs-booked">예정</h2>{rows(booked, (r) => `/parent/consultations/${r.id}/room`)}</section>}
            {waiting.length > 0 && <section className="grp" aria-labelledby="cs-wait"><h2 className="sec" id="cs-wait">선생님 확인 중</h2>{rows(waiting, toReq, true)}</section>}
            {!today && !todo.length && !booked.length && !waiting.length && <BState face="guide"><h3>진행 중인 상담이 없어요</h3><p className="muted">상담이 필요하면 묻고 전하기에서 말해 주세요. 선생님이 시간을 골라 보내 드려요.</p></BState>}
            {past.length > 0 && (more
              ? <section className="grp" aria-labelledby="cs-past"><h2 className="sec" id="cs-past">지난 상담</h2>{rows(past, toReq, true)}</section>
              : <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 상담 {past.length}건</span>{Ic.chev}</button>)}
            <p className="cnote">상담 신청은 가운데 묻고 전하기에서 할 수 있어요</p>
          </>
        )}
      </main>
    </>
  );
}
