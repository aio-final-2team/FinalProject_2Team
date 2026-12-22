/* 학부모 v2 · 전체(P10)와 알림(P9). 캔버스 형태 그대로.
   전체에는 내 정보 시트에 있던 것(내 AI 기억·동의·계정·로그아웃)이 들어온다(12/22 성주). */
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { kstDate, kstDay, useCalendar } from "@/api/staff";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI } from "@/domain/notes";
import { Av, BackTop, Ic } from "./ParentV2Layout";
import { hm, md, useChild, useTodayBooking, useTodayRequests } from "./data";

type Row = { to: string; t: string; d?: string };

export function AllV2() {
  const { child } = useChild();
  const { consult } = useTodayRequests();
  const booking = useTodayBooking(consult?.id);
  const [q, setQ] = useState("");
  const next = (useCalendar(kstDate(0), kstDate(30)).data ?? [])[0];
  const name = child ? nameI(child.display_name) : "우리 아이";
  const groups = useMemo(() => {
    const g: { name: string; rows: Row[] }[] = [
      { name, rows: [
        { to: "/parent/consultations", t: "상담", d: booking ? `오늘 ${hm(booking.booking.period.start)} 예약 있음` : undefined },
        { to: "/parent/all/care-history", t: "투약·귀가 기록", d: "지난 요청과 처리 결과" },
        ...(SHOW_OPTIONAL_FEATURES ? [{ to: "/parent/bus", t: "등하원 버스", d: "운행 중일 때는 홈 맨 위에도 떠요" }] : []),
        { to: "/parent/child", t: "아이 앨범", d: "선생님이 보낸 사진과 성장 영상" },
      ] },
      { name: "원", rows: [
        { to: "/parent/schedule", t: "원 일정", d: next ? `${md(next.date)} ${next.title}` : "가정통신문에서 나온 날짜" },
        { to: "/parent/feed?tab=org", t: "원 소식", d: "원에서 올린 소식" },
      ] },
      { name: "설정", rows: [
        { to: "/parent/memory", t: "내 AI 기억", d: "유치온 친구가 기억하는 내용" },
        { to: "/consents", t: "보호자 동의 내역" },
        { to: "/account", t: "내 정보", d: "계정 정보와 로그아웃" },
      ] },
    ];
    const k = q.trim();
    return g.map((x) => ({ ...x, rows: k ? x.rows.filter((r) => (r.t + (r.d ?? "")).includes(k)) : x.rows })).filter((x) => x.rows.length);
  }, [q, name, booking, next]);

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 10 }}>
        <h1 className="ttl">전체</h1>
        <label className="search" role="search">{Ic.search}<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="기능 이름으로 찾기 (예: 일정, 동의)" aria-label="기능 찾기" style={{ flex: 1, border: 0, outline: 0, background: "transparent", font: "inherit", color: "var(--ink)", minWidth: 0 }} /></label>
      </header>
      <main className="body">
        {groups.map((g) => (
          <section key={g.name} className="grp">
            <p className="sec">{g.name}</p>
            <div className="card" style={{ padding: "4px 16px", gap: 0 }}>
              <div className="list">
                {g.rows.map((r) => <Link key={r.to} className="li" to={r.to}><div className="grow"><p className="t">{r.t}</p>{r.d && <p className="d">{r.d}</p>}</div><span className="go" aria-hidden="true">›</span></Link>)}
              </div>
            </div>
          </section>
        ))}
        {!groups.length && <p className="small" style={{ textAlign: "center" }}>'{q.trim()}'에 맞는 기능이 없어요.</p>}
      </main>
    </>
  );
}

const TONE: Record<string, string> = { note_sent: "c5", note_corrected: "c5", bus_arriving: "c3" };

/** 같은 제목·내용 알림이 이어지면 가장 최근 것 하나로 묶는다 */
function bundle(items: Notification[]) {
  const out: { n: Notification; more: number; unread: boolean }[] = [];
  for (const n of items) {
    const last = out[out.length - 1];
    if (last && last.n.kind === n.kind && last.n.title === n.title && (last.n.body ?? "") === (n.body ?? "")) { last.more += 1; if (!n.read_at) last.unread = true; }
    else out.push({ n, more: 0, unread: !n.read_at });
  }
  return out;
}

export function AlertsV2() {
  const list = useNotifications();
  const read = useReadNotification();
  const nav = useNavigate();
  const items = list.data?.items ?? [];
  const day = (n: Notification) => kstDay(n.deliver_after);
  const groups = [
    { name: "오늘", items: items.filter((n) => day(n) === kstDate(0)) },
    { name: "어제", items: items.filter((n) => day(n) === kstDate(-1)) },
    { name: "지난 알림", items: items.filter((n) => day(n) < kstDate(-1)) },
  ].filter((g) => g.items.length);
  const go = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    if (n.request_id) nav(`/parent/requests/${n.request_id}`);
    else if (n.subject_type === "daily_note" || n.kind.startsWith("note_")) nav(`/parent/notes/${day(n)}`);
    else if (n.kind === "bus_arriving") nav("/parent/bus");
  };
  return (
    <>
      <BackTop to="/parent/home" label="홈" title="알림" />
      <main className="body">
        {list.isPending ? <div className="skel" /> : list.isError ? (
          <div className="card"><h3>알림을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => list.refetch()}>다시 불러오기</button></div>
        ) : !groups.length ? <div className="card"><h3>아직 받은 알림이 없어요</h3></div> : groups.map((g) => (
          <section key={g.name} className="grp">
            <p className="sec">{g.name}</p>
            <div className="card" style={{ padding: "4px 16px" }}>
              <div className="list">
                {bundle(g.items).map(({ n, more, unread }) => (
                  <button key={n.id} type="button" className="li" onClick={() => go(n)}>
                    <Av size="sm" tone={TONE[n.kind] ?? "c2"}>{n.kind === "bus_arriving" ? Ic.bus : Ic.bell}</Av>
                    <div className="grow">
                      <p className="t" style={{ fontWeight: unread ? 700 : 500 }}>{n.title}</p>
                      <p className="d">{[n.body, g.name === "지난 알림" ? `${md(day(n))} ${hm(n.deliver_after)}` : hm(n.deliver_after), more ? `같은 알림 ${more + 1}번` : ""].filter(Boolean).join(" · ")}</p>
                    </div>
                    {unread && <span className="unread" aria-label="읽지 않음" />}
                  </button>
                ))}
              </div>
            </div>
          </section>
        ))}
      </main>
    </>
  );
}

/** 원 일정: 앞으로 30일, 가정통신문에서 나온 날짜 */
export function ScheduleV2() {
  const cal = useCalendar(kstDate(0), kstDate(30));
  const items = cal.data ?? [];
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="원 일정" sub="앞으로 30일, 가정통신문에서 나온 날짜예요" />
      <main className="body">
        {cal.isPending ? <div className="skel" /> : cal.isError ? (
          <div className="card"><h3>일정을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => cal.refetch()}>다시 불러오기</button></div>
        ) : items.length === 0 ? (
          <div className="card"><h3>앞으로 30일 안에 잡힌 원 일정이 없어요</h3></div>
        ) : (
          <div className="card rlist">
            {items.map((e) => (
              <div key={`${e.date}-${e.title}`} className="rrow" style={{ cursor: "default" }}>
                <span className="sdate"><b>{Number(e.date.slice(8, 10))}</b><span>{Number(e.date.slice(5, 7))}월</span></span>
                <span className="rmain"><b>{e.title}</b><span className="rst">{"일월화수목금토"[new Date(`${e.date}T12:00:00Z`).getUTCDay()]}요일</span></span>
              </div>
            ))}
          </div>
        )}
      </main>
    </>
  );
}
