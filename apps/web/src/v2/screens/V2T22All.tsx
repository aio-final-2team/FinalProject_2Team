/* 선생님 전체. 12/18 성주: 캔버스 v2 아트보드 V2T22All 모양 그대로.
   이름과 반은 로그인한 선생님 것만 보여 주고, 세지 않은 숫자는 적지 않는다. 맨 위 칸은 학부모 전체처럼 기능 이름으로 찾는다 */
import { Fragment, useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { Chev } from "../live/Icons";
import { ThemeRow } from "../live/ThemeRow";
import { AddButton } from "../live/HomeParts";

type Row = { to: string; t: string; m?: string; ic: ReactNode; lav?: boolean };
const Ic = ({ children }: { children: ReactNode }) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
);
const GROUPS: { name: string; rows: Row[] }[] = [
  { name: "우리 반", rows: [
    { to: "/teacher/notes/past?from=all", t: "보낸 알림장", m: "날짜별 알림장과 보호자 답장", ic: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></> },
    { to: "/teacher/care", t: "오늘 케어", ic: <><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></> },
    { to: "/teacher/bus", t: "통학버스", ic: <><path d="M8 6v6" /><path d="M15 6v6" /><path d="M2 12h19.6" /><path d="M18 18h3s.5-1.7.8-2.8c.1-.4.2-.8.2-1.2 0-.4-.1-.8-.2-1.2l-1.4-5C20.1 6.8 19.1 6 18 6H4a2 2 0 0 0-2 2v10h3" /><circle cx="7" cy="18" r="2" /><path d="M9 18h5" /><circle cx="16" cy="18" r="2" /></> },
    { to: "/teacher/photos", t: "사진", m: "오늘 사진과 지난 사진, 가정에 보내기", ic: <><rect width="18" height="18" x="3" y="3" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21" /></> },
    { to: "/teacher/consults", t: "상담", ic: <><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" /><path d="M8 12h.01" /><path d="M12 12h.01" /><path d="M16 12h.01" /></> },
    { to: "/teacher/class-consents", t: "보호자 동의 현황", ic: <><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z" /><path d="m9 12 2 2 4-4" /></> },
    { to: "/teacher/class-faces", t: "얼굴 등록 현황", ic: <><path d="M3 7V5a2 2 0 0 1 2-2h2" /><path d="M17 3h2a2 2 0 0 1 2 2v2" /><path d="M21 17v2a2 2 0 0 1-2 2h-2" /><path d="M7 21H5a2 2 0 0 1-2-2v-2" /><path d="M8 14s1.5 2 4 2 4-2 4-2" /><path d="M9 9h.01" /><path d="M15 9h.01" /></> },
    { to: "/teacher/join-requests", t: "보호자 연결 요청", ic: <><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M19 8v6" /><path d="M22 11h-6" /></> },
  ] },
  { name: "원", rows: [
    { to: "/teacher/feed", t: "원 소식", m: "원에서 학부모님께 올린 글", ic: <><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" /></> },
    { to: "/teacher/class", t: "식단표", ic: <><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2" /><path d="M7 2v20" /><path d="M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7" /></> },
    { to: "/teacher/notices", t: "가정통신문", ic: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M12 18v-6M9 15l3-3 3 3" /></> },
    { to: "/teacher/calendar", t: "원 일정", ic: <><rect width="18" height="18" x="3" y="4" rx="2" /><path d="M16 2v4" /><path d="M8 2v4" /><path d="M3 10h18" /></> },
  ] },
  { name: "설정", rows: [
    { to: "/teacher/memory", t: "내 AI 기억", m: "AI가 배운 말투와 규칙, 끄거나 지우기", ic: <><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></> },
    { to: "/teacher/busy", t: "바쁜 시간", ic: <><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></> },
    { to: "/teacher/me", t: "내 정보", m: "계정 관리", ic: <><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" /><circle cx="12" cy="12" r="3" /></> },
    { to: "/consents", t: "동의 내역", ic: <><rect width="18" height="11" x="3" y="11" rx="2" /><path d="M7 11V7a5 5 0 0 1 10 0v4" /></> },
  ] },
];

/* 찾을 때만 나오는 아래 메뉴 화면(12/30 QA). 평소에는 메뉴와 겹쳐서 넣지 않는다 */
const TABS: { name: string; rows: Row[] } = { name: "메뉴", rows: [
  { to: "/teacher/records", t: "관찰 기록", m: "아이 관찰과 사진 남기기", ic: <path d="M12 5v14M5 12h14" /> },
  { to: "/teacher/home", t: "홈", m: "오늘 할 일", ic: <><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z" /></> },
  { to: "/teacher/notes", t: "오늘 알림장", m: "초안 만들기, 확인, 보내기", ic: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></> },
  { to: "/teacher/ask", t: "AI에게 묻기", m: "원 자료와 일정, 오늘 할 일 묻기", ic: <><path d="M5 5h14v10H9l-4 4z" /></> },
  { to: "/teacher/inbox", t: "받은함", m: "보호자 문의, 상담, 민원", ic: <><path d="M22 12h-6l-2 3h-4l-2-3H2" /><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z" /></> },
] };

export default function V2T22All() {
  const { user, signOut } = useSession();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const k = q.trim();
  const groups = (k ? [TABS, ...GROUPS] : GROUPS).map((g) => ({ ...g, rows: g.rows.filter((r) => (r.t + (r.m ?? "")).includes(k)) }));
  const theme = "화면 모드".includes(k);
  const sub = [user?.display_name, ...(user?.classrooms ?? []).map((c) => c.name)].filter(Boolean).join(" · ");
  return (
    <>
      <header className="hd"><div className="f1"><h1>전체</h1>{sub && <p className="sub num">{sub}</p>}</div><div className="acts"><AddButton /></div></header>
      <main className="main" style={{ gap: "10px" }}>
        <label className="srch" role="search"><Ic><circle cx="11" cy="11" r="8" /><path d="m21 21-4.3-4.3" /></Ic>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="기능 이름으로 찾기 (예: 일정, 동의)" aria-label="기능 찾기" style={{ flex: 1, minWidth: 0, border: 0, outline: 0, background: "transparent", font: "inherit", color: "var(--ink)" }} />
        </label>
        {groups.map((g, i) => {
          const last = i === groups.length - 1 && theme;
          return (g.rows.length > 0 || last) && (
            <Fragment key={g.name}>
              <p className="gt" style={{ fontSize: "16px" }}>{g.name}</p>
              <section className="card flush"><div className="list">
                {g.rows.map((r) => (
                  <Link key={r.to} to={r.to} className="li">
                    <span className={`ibx${r.lav ? " lav" : ""}`}><Ic>{r.ic}</Ic></span>
                    <div className="f1"><p className="t" style={{ fontSize: "15px" }}>{r.t}</p>{r.m && <p className="m">{r.m}</p>}</div>
                    <span className="chev"><Chev /></span>
                  </Link>
                ))}
                {last && <ThemeRow />}
              </div></section>
            </Fragment>
          );
        })}
        {!theme && groups.every((g) => !g.rows.length) && <p className="cap" style={{ textAlign: "center" }}>'{k}'에 맞는 기능이 없어요.</p>}
        {/* 로그아웃은 전체 맨 아래(12/24 성주). 넓은 화면은 옆 메뉴 맨 아래에 있어 여기서는 감춘다 */}
        <button type="button" className="btn gray all-out" onClick={() => { signOut(); nav("/login"); }}>로그아웃</button>
      </main>
    </>
  );
}
