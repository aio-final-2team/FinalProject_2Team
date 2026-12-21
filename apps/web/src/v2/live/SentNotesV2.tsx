import { Link, useParams, useSearchParams } from "react-router";
import { Back, Chev } from "./Icons";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { dayLong, Face, MealImg, thisWeek, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

/**
 * 보낸 알림장(아이별 목록) · 지난 알림장(날짜 목록) · 아이 알림장 한 장. 12/18 성주 결정 1-가: 목데이터로 새로 만든다.
 * 알림장 내용 문장은 캔버스 v2 '알림장 확인·보내기 확인' 화면 문장을 그대로 쓴다.
 */
/* 알림장 목록은 팀 API(GET /daily-notes?date&classroom_id) 그대로. 서버에 '보호자가 읽었는지' 칸이 없어서 읽음 대신
   보냄 여부(status·sent_at)와 보호자 답장(replies)을 보여 준다. 하이클래스 읽음 확인처럼 맨 위 숫자 막대 + 걸러 보기 */
export type Note = { id: string; child_id: string; note_date: string; status: "draft" | "needs_check" | "ready" | "sent"; sent_at: string | null; replies?: Reply[]; content?: { items: { key: string; label: string; value: string }[] }; photos?: { photo_id: string; file_url: string; caption?: string | null }[] };
const STATUS = { draft: "초안", needs_check: "확인 필요", ready: "보내기 전", sent: "보냄" };
const useNotes = (date: string) => {
  const cls = useClassId();
  return useQuery({ queryKey: ["v2-notes", cls, date], queryFn: () => api<{ items: Note[] }>(`/api/v1/daily-notes?date=${date}&classroom_id=${cls}&size=100`).then((r) => r.items) });
};
export const weekdaysBefore = (iso: string, n: number) => {
  const out: string[] = [];
  const d = new Date(`${iso}T00:00:00Z`);
  while (out.length < n) { d.setUTCDate(d.getUTCDate() - 1); if (d.getUTCDay() % 6) out.push(d.toISOString().slice(0, 10)); }
  return out;
};

function Head({ back, to, title, sub }: { back: string; to: string; title: string; sub: string }) {
  return <header className="hd"><div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div></header>;
}

/** 받침 따라 이/가 */
const iGa = (w: string) => { const c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c <= 11171 && c % 28 ? "이" : "가"; };
export const COMMON_KEYS = ["day", "supplies", "meal"];
/** 아이 줄 설명: 그 아이에게만 들어간 줄 이름으로. 없으면 '반 활동만' (보낸 시각보다 이게 중요, 12/21) */
export const whatWent = (items: { key: string; label: string }[]) => {
  const own = [...new Set(items.filter((l) => !COMMON_KEYS.includes(l.key)).map((l) => l.label))];
  if (!own.length) return "반 활동만 들어갔어요";
  const last = own[own.length - 1];
  return `반 활동과 ${own.join(", ")}${iGa(last)} 들어갔어요`;
};

/** 날짜별 보낸 알림장(12/21 프로토타입 '지난 알림장' 기준): 모든 가정이 받은 공통 알림장 한 장 + 아이별로 다른 줄만 펼쳐 보기.
 *  공통 줄은 서버와 같은 기준(day·supplies·meal), 그 밖(아이 메모·돌봄·보호자 요청)은 아이별 줄 */
export function SentList() {
  const [q] = useSearchParams();
  const { today } = thisWeek();
  const date = q.get("date") ?? today;
  const notes = useNotes(date);
  const kids = useKids();
  const [f, setF] = useState<"all" | "reply" | "unsent">("all");
  const [find, setFind] = useState("");
  const list = notes.data ?? [];
  const sent = list.filter((n) => n.sent_at).length;
  const replied = list.filter((n) => (n.replies?.length ?? 0) > 0).length;
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const first = list.find((n) => n.sent_at) ?? list[0];
  const common = first ? { ...first, content: { items: (first.content?.items ?? []).filter((l) => COMMON_KEYS.includes(l.key)) } } : null;
  const shown = list
    .filter((n) => (f === "reply" ? (n.replies?.length ?? 0) > 0 : f === "unsent" ? !n.sent_at : true))
    .filter((n) => !find.trim() || (kid(n.child_id)?.display_name ?? "").includes(find.trim()))
    .sort((a, b) => Number((b.replies?.length ?? 0) > 0) - Number((a.replies?.length ?? 0) > 0) || Number(!!a.sent_at) - Number(!!b.sent_at));
  return (
    <>
      <Head back="보낸 알림장" to="/teacher/notes/past" title={`${dayLong(date).replace(/ [월화수목금토일]요일$/, "")} 알림장`} sub={replied ? `보호자 답장 ${replied}` : ""} />
      <main className="main">
        {!notes.isLoading && list.length === 0 && <p className="cap">이 날 알림장이 없어요</p>}
        {common && (
          <>
            <p className="gt" style={{ fontSize: 16 }}>모든 가정이 받은 알림장</p>
            <NotePreview note={common} day={date} />
          </>
        )}
        {list.length > 0 && (
          <>
            <p className="gt" style={{ fontSize: 16 }}>아이별 알림장</p>
            <div className="chips">
              <button type="button" className={`pill${f === "all" ? " on" : ""}`} onClick={() => setF("all")}>전체 {list.length}</button>
              <button type="button" className={`pill${f === "reply" ? " on" : ""}`} onClick={() => setF("reply")}>답장 온 {replied}</button>
              {list.length > sent && <button type="button" className={`pill${f === "unsent" ? " on" : ""}`} onClick={() => setF("unsent")}>안 보냄 {list.length - sent}</button>}
            </div>
            <section className="card flush">
              <div style={{ padding: "12px 16px 4px" }}><input className="srch" style={{ width: "100%", background: "var(--fill)" }} placeholder="아이 이름으로 찾기" value={find} onChange={(e) => setFind(e.target.value)} aria-label="아이 이름으로 찾기" /></div>
              <div className="list">
                <KidNoteRows list={shown} date={date} />
              </div>
            </section>
          </>
        )}
      </main>
    </>
  );
}

/** 아이별 알림장 줄(보낸 직후·날짜별 화면 공통, 12/21): 무엇이 들어갔는지 + 펼치면 그 아이에게만 간 줄과 보호자 답장.
 *  반 활동만 + 답장 없음이면 누르지 않는 줄 */
export function KidNoteRows({ list, date, inline }: { list: Note[]; date: string; inline?: boolean }) {
  const kids = useKids();
  const [open, setOpen] = useState<string | null>(null);
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const own = (n: Note) => (n.content?.items ?? []).filter((l) => !COMMON_KEYS.includes(l.key));
  return <>{list.map((n) => {
                  const k = kid(n.child_id);
                  const mine = own(n);
                  const on = open === n.id;
                  const m = n.sent_at ? whatWent(n.content?.items ?? []) : STATUS[n.status]; /* 12/21: 보낸 시각 대신 무엇이 들어갔는지 */
                  const more = mine.length > 0 || (n.replies?.length ?? 0) > 0;
                  /* 반 활동만 들어가고 답장도 없으면 볼 것이 없어 누르지 않는 줄(12/21) */
                  if (!more) return (
                    <div key={n.id} className="li">
                      <Face name={k?.display_name ?? "?"} photo={k?.profile_photo} />
                      <div className="f1"><p className="t">{k?.display_name ?? "아이"}</p><p className="m">{m}</p></div>
                    </div>
                  );
                  return (
                    <div key={n.id}>
                      <button type="button" className="li" aria-expanded={on} onClick={() => setOpen(on ? null : n.id)} style={{ width: "100%", textAlign: "left" }}>
                        <Face name={k?.display_name ?? "?"} photo={k?.profile_photo} />
                        <div className="f1"><p className="t">{k?.display_name ?? "아이"}</p><p className="m num">{m}</p></div>
                        {(n.replies?.length ?? 0) > 0 && <span className="chip blue">답장 {(n.replies?.length ?? 0)}</span>}
                        <span className="chev" style={{ transform: on ? "rotate(90deg)" : undefined }}><Chev /></span>
                      </button>
                      {on && (
                        <div style={{ padding: "0 16px 14px 70px", display: "flex", flexDirection: "column", gap: 10 }}>
                          {mine.map((l, i) => <Part key={l.key + i} k={l.label} v={l.value} />)}
                          {n.replies?.map((r, i) => (
                            <div key={i} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                              <p className="cap">보호자 답장</p>
                              <div className="bub in" style={{ background: "var(--fill)", boxShadow: "none", maxWidth: "100%" }}>{r.body}</div>
                            </div>
                          ))}
                          {!inline && <Link to={`/teacher/notes/history/${n.child_id}?date=${date}`} className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>보호자가 받은 알림장 전체 보기</Link>}
                        </div>
                      )}
                    </div>
                  );
                })}</>;
}

export function PastRow({ date, today }: { date: string; today?: boolean }) {
  const n = useNotes(date).data ?? [];
  const sent = n.filter((x) => x.sent_at).length;
  const replied = n.filter((x) => (x.replies?.length ?? 0) > 0).length;
  const m = today && !sent ? (n.length ? "아직 보내지 않았어요" : "아직 쓰지 않았어요") : !n.length ? "알림장 없음" : sent < n.length ? `${n.length - sent}명은 아직 보내지 않았어요` : ""; /* 다 보냈으면 날짜만 */
  const body = <div className="f1"><p className="t">{dayLong(date)}</p>{m && <p className="m num">{m}</p>}</div>;
  if (today && !sent) return <div className="li">{body}</div>; /* 보내기 전 오늘 알림장은 '오늘 알림장' 흐름에서 본다 */
  return (
    <Link to={`/teacher/notes/history?date=${date}`} className="li">
      {body}
      {replied > 0 && <span className="chip blue">답장 {replied}</span>}
      <span className="chev"><Chev /></span>
    </Link>
  );
}

export function PastList() {
  const { today } = thisWeek();
  const [q] = useSearchParams();
  const fromAll = q.get("from") === "all"; /* 전체 메뉴에서 들어오면 전체로 돌아간다(12/21: 오늘 알림장과 따로) */
  return (
    <>
      <Head back={fromAll ? "전체" : "오늘 알림장"} to={fromAll ? "/teacher/all" : "/teacher/notes"} title="보낸 알림장" sub="" />
      <main className="main">
        <p className="gt" style={{ fontSize: 16 }}>오늘</p>
        <section className="card flush"><div className="list"><PastRow date={today} today /></div></section>
        <p className="gt" style={{ fontSize: 16 }}>지난 알림장 <span className="cap" style={{ fontWeight: 400 }}>최근 5일</span></p>
        <section className="card flush"><div className="list">{weekdaysBefore(today, 5).map((d) => <PastRow key={d} date={d} />)}</div></section>
      </main>
    </>
  );
}

/** 아이별 보낸 알림장. GET /daily-notes?date&classroom_id 중 이 아이 것(NoteView): content.items(NoteLine), photos, sent_at. 식사는 식단표·급식 사진 */
type Reply = { request_id: string; body: string; status: string; created_at: string };
type SentNote = { id: string; child_id: string; status: string; sent_at: string | null; replies?: Reply[]; content: { items: { key: string; label: string; value: string }[] }; photos?: { photo_id: string; file_url: string; caption?: string | null }[] };
export function SentOne() {
  const { childId = "" } = useParams();
  const [q] = useSearchParams();
  const { today } = thisWeek();
  const day = q.get("date") ?? today;
  const cls = useClassId();
  const name = useKids().data?.find((k) => k.id === childId)?.display_name ?? "";
  const notes = useQuery({ queryKey: ["v2-sent-one", cls, day], queryFn: () => api<{ items: SentNote[] }>(`/api/v1/daily-notes?date=${day}&classroom_id=${cls}&size=100`).then((r) => r.items) });
  const note = notes.data?.find((n) => n.child_id === childId);
  const sentAt = note?.sent_at ? new Date(Date.parse(note.sent_at) + 9 * 3600_000).toISOString().slice(11, 16) : null;
  return (
    <>
      <Head back="보낸 알림장" to={`/teacher/notes/history${q.get("date") ? `?date=${day}` : ""}`} title={`${name} 알림장`} sub={[dayLong(day), note && !sentAt ? "아직 안 보냄" : ""].filter(Boolean).join(" · ")} />
      <main className="main">
        {!notes.isLoading && !note ? (
          <section className="card" style={{ alignItems: "center", textAlign: "center", padding: "28px 20px", gap: 8 }}>
            <img src="/v2/on.svg" alt="" style={{ width: 44, height: 44 }} />
            <p className="hl">이 날 알림장이 없어요</p>
          </section>
        ) : note && (
          <>
            <NotePreview note={note} day={day} />
            {!!note.replies?.length && <Replies list={note.replies} name={name} />}
          </>
        )}
      </main>
    </>
  );
}

/** 보호자 답장. 답한 뒤(sent_or_booked·completed)는 '답장함', 그 전은 받은함에서 답하도록 안내 */
const DONE = ["sent_or_booked", "completed"];
function Replies({ list, name }: { list: Reply[]; name: string }) {
  return (
    <section className="card" style={{ flex: "none", gap: 10 }}>
      <p className="hl">보호자 답장 {list.length}</p>
      {list.map((r) => {
        const done = DONE.includes(r.status);
        return (
          <div key={r.request_id} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <p className="cap">{name} 보호자</p>
            <div className="bub in" style={{ background: "var(--fill)", boxShadow: "none", maxWidth: "100%" }}>{r.body}</div>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <span className="cap">{done ? "답장했어요" : "아직 답하지 않았어요"}</span>
              {!done && <Link to="/teacher/inbox" className="btn gray sm">받은함에서 답하기</Link>}
            </div>
          </div>
        );
      })}
    </section>
  );
}

function NotePhotoImg({ url, alt }: { url: string; alt: string }) {
  const src = usePhotoUrl(url).data;
  return src ? <img src={src} alt={alt} className="pic" /> : null;
}

function Part({ k, v }: { k: string; v: string }) {
  return <div><span className="chip">{k}</span><p style={{ marginTop: 6, fontSize: 15 }}>{v}</p></div>;
}

/** 보호자가 받는 알림장 모습(대표 사진 → 줄들 → 식사 사진). 보낸 알림장과 보내기 전 미리 보기가 같이 쓴다 */
export function NotePreview({ note, day }: { note: { content: { items: { key: string; label: string; value: string }[] }; photos?: { photo_id?: string; file_url: string; caption?: string | null }[] }; day: string }) {
  const meal = useWeekMenu(day, day).data[0];
  const mealPhoto = useMealPhotos(day, day).data?.[0];
  const lines = note.content.items.filter((l) => l.key !== "meal");
  return (
    <section className="card" style={{ padding: 0, overflow: "hidden", flex: "none" }}>
      <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 12 }}>
        {note.photos?.map((photo) => <NotePhotoImg key={photo.photo_id ?? photo.file_url} url={photo.file_url} alt={photo.caption ?? "활동 사진"} />)}
        {lines.map((l, i) => <Part key={l.key + i} k={l.label} v={l.value} />)}
        {meal && (
          <div>
            <span className="chip">식사</span>
            <MealImg photo={mealPhoto} alt="오늘 점심 참고 사진" className="pic sm" style={{ marginTop: 8 }} />
            <div style={{ marginTop: 8, fontSize: 15, lineHeight: 1.5, display: "flex", flexDirection: "column", gap: 2 }}>
              <p><b style={{ fontWeight: 700 }}>점심:</b> {meal.lunch}</p>
              {meal.snack && <p><b style={{ fontWeight: 700 }}>간식:</b> {meal.snack}</p>}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
