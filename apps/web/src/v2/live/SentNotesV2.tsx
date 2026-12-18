import { Link, useParams, useSearchParams } from "react-router";
import { Back, Chev } from "./Icons";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { dayLong, Face, MealImg, thisWeek, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

/**
 * 보낸 알림장(아이별 목록) · 지난 알림장(날짜 목록) · 아이 알림장 한 장. 12/18 성주 결정 1-가: 목데이터로 새로 만든다.
 * 알림장 내용 문장은 캔버스 v2 '알림장 확인·보내기 확인' 화면 문장을 그대로 쓴다.
 */
/* 알림장 목록은 팀 API(GET /daily-notes?date&classroom_id) 그대로. 서버에 '보호자가 읽었는지' 칸이 없어서 읽음 대신
   보냄 여부(status·sent_at)와 보호자 답장(replies)을 보여 준다. 하이클래스 읽음 확인처럼 맨 위 숫자 막대 + 걸러 보기 */
type Note = { id: string; child_id: string; note_date: string; status: "draft" | "needs_check" | "ready" | "sent"; sent_at: string | null; replies: { body: string; created_at: string }[] };
const STATUS = { draft: "초안", needs_check: "확인 필요", ready: "보내기 전", sent: "보냄" };
const hm = (iso: string) => new Date(new Date(iso).getTime() + 9 * 3600_000).toISOString().slice(11, 16);
const useNotes = (date: string) => {
  const cls = useClassId();
  return useQuery({ queryKey: ["v2-notes", cls, date], queryFn: () => api<{ items: Note[] }>(`/api/v1/daily-notes?date=${date}&classroom_id=${cls}&size=100`).then((r) => r.items) });
};
const weekdaysBefore = (iso: string, n: number) => {
  const out: string[] = [];
  const d = new Date(`${iso}T00:00:00Z`);
  while (out.length < n) { d.setUTCDate(d.getUTCDate() - 1); if (d.getUTCDay() % 6) out.push(d.toISOString().slice(0, 10)); }
  return out;
};

function Head({ back, to, title, sub }: { back: string; to: string; title: string; sub: string }) {
  return <header className="hd"><div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1><p className="sub num">{sub}</p></div></header>;
}

export function SentList() {
  const [q] = useSearchParams();
  const { today } = thisWeek();
  const date = q.get("date") ?? today;
  const notes = useNotes(date);
  const kids = useKids();
  const [f, setF] = useState<"all" | "reply" | "unsent">("all");
  const list = notes.data ?? [];
  const sent = list.filter((n) => n.sent_at).length;
  const replied = list.filter((n) => n.replies.length > 0).length;
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const shown = list
    .filter((n) => (f === "reply" ? n.replies.length > 0 : f === "unsent" ? !n.sent_at : true))
    .sort((a, b) => Number(b.replies.length > 0) - Number(a.replies.length > 0) || Number(!!a.sent_at) - Number(!!b.sent_at));
  return (
    <>
      <Head back={q.get("date") ? "지난 알림장" : "알림장"} to={q.get("date") ? "/teacher/notes/past" : "/teacher/notes/sent"} title="보낸 알림장" sub={dayLong(date)} />
      <main className="main">
        {list.length > 0 && (
          <section className="card">
            <div className="row" style={{ alignItems: "baseline", gap: 6 }}><b className="num" style={{ fontSize: 26, letterSpacing: "-.02em" }}>{sent}</b><span className="cap" style={{ fontSize: 14 }}>/ {list.length}명에게 보냄</span>{replied > 0 && <span className="chip blue" style={{ marginLeft: "auto" }}>답장 {replied}</span>}</div>
            <div style={{ height: 8, borderRadius: 4, background: "var(--fill2)", overflow: "hidden" }}><div style={{ width: `${(sent / list.length) * 100}%`, height: "100%", background: "var(--blue)", borderRadius: 4 }} /></div>
          </section>
        )}
        <div className="chips">
          <button type="button" className={`pill${f === "all" ? " on" : ""}`} onClick={() => setF("all")}>전체 {list.length}</button>
          <button type="button" className={`pill${f === "reply" ? " on" : ""}`} onClick={() => setF("reply")}>답장 온 {replied}</button>
          <button type="button" className={`pill${f === "unsent" ? " on" : ""}`} onClick={() => setF("unsent")}>안 보냄 {list.length - sent}</button>
        </div>
        <section className="card flush"><div className="list">
          {shown.map((n) => {
            const k = kid(n.child_id);
            return (
              <Link key={n.id} to={`/teacher/notes/history/${n.child_id}${q.get("date") ? `?date=${date}` : ""}`} className="li">
                <Face name={k?.display_name ?? "?"} photo={k?.profile_photo} />
                <div className="f1"><p className="t">{k?.display_name ?? "아이"}</p><p className="m num">{n.sent_at ? `${hm(n.sent_at)} 보냄` : STATUS[n.status]}</p></div>
                {n.replies.length > 0 && <span className="chip blue">답장 {n.replies.length}</span>}
                <span className="chev"><Chev /></span>
              </Link>
            );
          })}
        </div></section>
        {!notes.isLoading && list.length === 0 && <p className="cap">이 날 알림장이 없어요</p>}
      </main>
    </>
  );
}

function PastRow({ date }: { date: string }) {
  const n = useNotes(date).data ?? [];
  const sent = n.filter((x) => x.sent_at).length;
  const replied = n.filter((x) => x.replies.length > 0).length;
  return (
    <Link to={`/teacher/notes/history?date=${date}`} className="li">
      <div className="f1"><p className="t">{dayLong(date)}</p><p className="m num">{n.length ? `${n.length}명 중 ${sent}명에게 보냄` : "알림장 없음"}</p></div>
      {replied > 0 && <span className="chip blue">답장 {replied}</span>}
      <span className="chev"><Chev /></span>
    </Link>
  );
}

export function PastList() {
  const { today } = thisWeek();
  return (
    <>
      <Head back="알림장" to="/teacher/notes/sent" title="지난 알림장" sub="최근 5일" />
      <main className="main">
        <section className="card flush"><div className="list">{weekdaysBefore(today, 5).map((d) => <PastRow key={d} date={d} />)}</div></section>
      </main>
    </>
  );
}

export function SentOne() {
  const { childId = "" } = useParams();
  const [q] = useSearchParams();
  const d = q.get("date");
  const { today } = thisWeek();
  const name = useKids().data?.find((k) => k.id === childId)?.display_name ?? "";
  const isHaneul = name === "하늘" && !d;
  const day = d ?? today;
  const meal = useWeekMenu(day, day).data[0];
  const mealPhoto = useMealPhotos(day, day).data?.[0];
  return (
    <>
      <Head back="보낸 알림장" to={`/teacher/notes/history${d ? `?date=${d}` : ""}`} title={`${name} 알림장`} sub={`${dayLong(d ?? today)} · 16:47 보냄`} />
      <main className="main">
        <section className="card" style={{ padding: 0, overflow: "hidden" }}>
          <img src="/v2/p2.jpg" alt="낙엽 모으기 활동 사진" style={{ width: "100%", aspectRatio: "16 / 10", maxHeight: 260, objectFit: "cover", display: "block" }} />
          <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 12 }}>
            <Part k="반 활동" v="바깥놀이에서 낙엽을 모아 크기 순서대로 늘어놓았어요." />
            {isHaneul && <Part k="관찰 기록" v={'가장 작은 잎에 "아기 잎"이라고 이름 붙였어요.'} />}
            {isHaneul && <Part k="보호자 요청" v="감기 시럽 3ml를 점심 먹은 뒤 먹였어요." />}
            <Part k="준비물" v="내일 체육복" />
            {meal && (
              <div>
                <span className="chip">식사</span>
                <div className="row" style={{ gap: 12, marginTop: 8, alignItems: "center" }}>
                  <MealImg photo={mealPhoto} alt="오늘 점심 참고 사진" style={{ width: 64, height: 64, borderRadius: 12, flex: "none" }} />
                  <p style={{ fontSize: 15, lineHeight: 1.45 }}>{meal.lunch}<br /><span className="cap">간식 {meal.snack}</span></p>
                </div>
              </div>
            )}
          </div>
        </section>
      </main>
    </>
  );
}

function Part({ k, v }: { k: string; v: string }) {
  return <div><span className="chip">{k}</span><p style={{ marginTop: 6, fontSize: 15 }}>{v}</p></div>;
}
