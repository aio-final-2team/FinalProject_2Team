import { addDaysKST, hmKST } from "@/domain/datetime";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { OnState, LoadFail, LoadFailLine, Fail, Who } from "./OnState";
import { Back, Chev } from "./Icons";
import { useState } from "react";
import { useMutation, useQueries, useQuery } from "@tanstack/react-query";
import { calendarQuery } from "@/api/staff";
import { api, ApiError } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { useNotes as useClassNotes } from "@/api/notes";
import { useRequest } from "@/api/requests";
import { findCardsOf, useCardsOf } from "@/api/reviews";
import { NoteCorrectSheet } from "./NoteCorrectSheet";
import { COMMON_KEYS, isCareLine, noMd, noteSections, receivedLabel, receivedLines, sortChildNotes, type DailyNote, type NoteReply } from "@/domain/notes";
import { isCancelled, isNoteReplyDone } from "@/domain/status";
import { CareLines } from "../CareLines";
import { dayLong, Face, thisWeek, useClassId, useKids, useMealPhotos } from "./media";
import { PAGE, SPAN, daysBefore, spanOf } from "./pastDays";
import { dayWord, hm, mdText } from "./when";

/**
 * 보낸 알림장(아이별 목록) · 지난 알림장(날짜 목록) · 아이 알림장 한 장. 12/18 성주 결정 1-가: 목데이터로 새로 만든다.
 * 알림장 내용 문장은 캔버스 v2 '알림장 확인·보내기 확인' 화면 문장을 그대로 쓴다.
 */
/* 알림장 목록은 팀 API(GET /daily-notes?date&classroom_id) 그대로. 서버에 '보호자가 읽었는지' 칸이 없어서 읽음 대신
   보냄 여부(status·sent_at)와 보호자 답장(replies)을 보여 준다. 하이클래스 읽음 확인처럼 맨 위 숫자 막대 + 걸러 보기 */
type Note = DailyNote;
const STATUS = { draft: "초안", needs_check: "확인 필요", ready: "보내기 전", sent: "보냄" };
const useNotes = (date: string) => useClassNotes(useClassId(), date);

function Head({ back, to, title, sub }: { back: string; to: string; title: string; sub: string }) {
  return <header className="hd"><div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div></header>;
}

export { COMMON_KEYS };
const minus = (iso: string, n: number) => addDaysKST(iso, -n);

const sameLine = (left: Note["content"]["items"][number], right: Note["content"]["items"][number]) =>
  left.key === right.key && left.label === right.label && left.value === right.value;

export function sharedNote(notes: Note[]) {
  const first = notes[0];
  if (!first) return null;
  const items = first.content.items.filter((line) => COMMON_KEYS.includes(line.key) &&
    notes.every((note) => note.content.items.some((item) => sameLine(item, line))));
  const photos = first.photos?.filter((photo) =>
    notes.every((note) => note.photos?.some((item) => item.photo_id === photo.photo_id)));
  return { ...first, content: { items }, photos };
}

export function noteDifferences(note: Note, common: Note | null) {
  return {
    ...note,
    content: { items: note.content.items.filter((line) =>
      !common?.content.items.some((item) => sameLine(line, item))) },
    photos: note.photos?.filter((photo) => !common?.photos?.some((item) => item.photo_id === photo.photo_id)),
  };
}
export const hasPersonalDiff = (note: Note, common: Note | null) => {
  const diff = noteDifferences(note, common);
  return receivedLines(diff.content.items).length > 0 || !!diff.photos?.length;
};
/** 아이 줄 설명: 그 아이에게만 들어간 줄 이름만. 반 활동은 위 공통 내용에 있어 줄마다 되풀이하지 않는다(12/29 성주 정리) */
export const whatWent = (own: { key: string; label: string }[]) => [...new Set(own.map((l) => receivedLabel(l)))].join(", ");

/** 날짜별 보낸 알림장(12/21 프로토타입 '지난 알림장' 기준): 모든 가정이 받은 공통 알림장 한 장 + 아이별로 다른 줄만 펼쳐 보기.
 *  공통 줄은 서버와 같은 기준(day·supplies·meal), 그 밖(아이 메모·돌봄·보호자 요청)은 아이별 줄 */
/* 12/23 발송 결과(GET .../delivery)와 다시 보내기(POST .../delivery/retry). 앱 알림이 안 갔을 때만 띠를 띄운다(가는 중 문구는 뺌, 12/29 성주) */
type Delivery = { failed_count: number; pending_count: number; retryable_count: number };
function DeliveryBand({ inputId }: { inputId: string }) {
  const path = `/api/v1/daily-notes/drafts/${inputId}/delivery`;
  const [msg, setMsg] = useState("");
  const q = useQuery({ queryKey: ["note-delivery", inputId], queryFn: () => api<Delivery>(path), retry: false, staleTime: 0,
    refetchInterval: (x) => (x.state.data?.pending_count ? 15_000 : false) });
  const retry = useMutation({
    mutationFn: () => api<{ requeued_count: number }>(`${path}/retry`, { method: "POST" }),
    onSuccess: ({ requeued_count: n }) => setMsg(n ? `${n}명에게 다시 보내고 있어요` : "다시 보낼 알림이 없어요"),
    onError: (e) => setMsg(e instanceof ApiError && e.status !== 500 && e.message ? e.message : "다시 보내지 못했어요. 다시 눌러 주세요."),
    onSettled: () => void q.refetch(),
  });
  if (q.error instanceof ApiError && q.error.status === 404) return null;
  /* 발송 결과를 못 불러오면 말없이 숨기지 않는다. 안 간 보호자가 있어도 모르고 지나간다 */
  if (q.isError) return (
    <section className="card" aria-label="앱 알림 발송 결과" style={{ gap: 8 }}>
      <LoadFailLine text="앱 알림 발송 결과를 불러오지 못했어요" onRetry={() => void q.refetch()} />
    </section>
  );
  if (!q.data) return null;
  const { failed_count: failed, retryable_count: can } = q.data;
  if (!failed) return msg ? <p className="fn num" role="status" aria-label="앱 알림 발송 결과">{msg}</p> : null;
  return (
    <section className="card" aria-label="앱 알림 발송 결과" style={{ gap: 8 }}>
      <div className="row" style={{ gap: 10, alignItems: "center" }}>
        <div className="f1" style={{ minWidth: 0 }} role="status">
          <p className="hl">앱 알림이 안 간 보호자 {failed}명</p>
          <p className="fn" style={{ marginTop: 2 }}>{msg || (can ? "알림장은 앱에 들어가 있어요. 알림만 다시 보낼 수 있어요." : "지금은 다시 보낼 수 없어요. 보호자께 직접 알려 주세요.")}</p>
        </div>
        {failed > 0 && can > 0 && <button type="button" className="btn pri sm" style={{ flex: "none" }} disabled={retry.isPending} onClick={() => { setMsg(""); retry.mutate(); }}>{retry.isPending ? "보내는 중" : "다시 보내기"}</button>}
      </div>
    </section>
  );
}

export function SentList() {
  const [q] = useSearchParams();
  const { past } = (useLocation().state as { sentCount?: number; past?: string } | null) ?? {}; /* past: 지난 알림장에서 펼쳐 둔 주소. 돌아가면 그만큼 다시 보인다 */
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
  const common = sharedNote(list.filter((note) => note.status === "sent"));
  const deliveryInput = list.find((n) => n.sent_at && n.input_id)?.input_id;
  const names = Object.fromEntries((kids.data ?? []).map((k) => [k.id, k.display_name]));
  const hasPersonal = (n: Note) => hasPersonalDiff(n, common);
  const shown = sortChildNotes(
    list
      .filter((n) => (f === "reply" ? (n.replies?.length ?? 0) > 0 : f === "unsent" ? !n.sent_at : true))
      .filter((n) => !find.trim() || (kid(n.child_id)?.display_name ?? "").includes(find.trim())),
    names,
    hasPersonal,
  ).sort((a, b) => Number((b.replies?.length ?? 0) > 0) - Number((a.replies?.length ?? 0) > 0) || Number(!!a.sent_at) - Number(!!b.sent_at));
  return (
    <>
      <Head back="보낸 알림장" to={`/teacher/notes/past${past ?? ""}`} title={`${dayLong(date).replace(/ [월화수목금토일]요일$/, "")} 알림장`} sub={sent ? `${sent}명에게 보냄` : ""} />
      <main className="main">
        {deliveryInput && <DeliveryBand inputId={deliveryInput} />}
        {notes.isError && !notes.data ? (
          <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void notes.refetch()} />
        ) : !notes.isLoading && list.length === 0 && <OnState title="이 날 알림장이 없어요" />}
        <CommonNote note={common} notes={list.filter((n) => n.status === "sent")} />
        {list.length > 0 && (
          <>
            <p className="gt">아이별 알림장</p>
            {(replied > 0 || list.length > sent) && <div className="chips">
              <button type="button" className={`pill${f === "all" ? " on" : ""}`} onClick={() => setF("all")}>전체 {list.length}</button>
              {replied > 0 && <button type="button" className={`pill${f === "reply" ? " on" : ""}`} onClick={() => setF("reply")}>답장 온 {replied}</button>}
              {list.length > sent && <button type="button" className={`pill${f === "unsent" ? " on" : ""}`} onClick={() => setF("unsent")}>안 보냄 {list.length - sent}</button>}
            </div>}
            <section className="card flush">
              <div style={{ padding: "12px 0 8px" }}><input data-nodraft="" className="srch" style={{ width: "100%", background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} placeholder="아이 이름으로 찾기" value={find} onChange={(e) => setFind(e.target.value)} aria-label="아이 이름으로 찾기" /></div>
              <div className="list">
                <KidNoteRows key={date} list={shown} date={date} common={common} />
              </div>
            </section>
          </>
        )}
      </main>
    </>
  );
}

/** 아이별 알림장 줄: 누르면 펼치지 않고 바로 아이 알림장으로 들어간다(12/29 성주). 무엇이 들어갔는지와 답장·준비물 표시만 둔다 */
function KidNoteRows({ list, date, common }: { list: Note[]; date: string; common: Note | null }) {
  const kids = useKids();
  return <>{list.map((n) => {
    const k = kids.data?.find((x) => x.id === n.child_id);
    const replies = n.replies?.length ?? 0;
    const own = noteDifferences(n, common).content.items;
    const ownPhotos = noteDifferences(n, common).photos ?? [];
    const row = (
      <>
        <Face name={k?.display_name ?? "?"} photo={k?.profile_photo} />
        <div className="f1"><p className="t">{k?.display_name ?? "아이"}</p>{(!n.sent_at || own.length > 0 || ownPhotos.length > 0) && <p className="m">{n.sent_at ? (whatWent(own) || "아이 사진") : STATUS[n.status]}</p>}</div>
      </>
    );
    if (!n.sent_at) return <div key={n.id} className="li">{row}</div>;
    return (
      <Link key={n.id} to={`/teacher/notes/history/${n.child_id}?date=${date}`} className="li">
        {row}
        {!own.length && !ownPhotos.length && <span className="chip">반 공통 내용만</span>}
        {n.supplies_checked_at && <span className="chip">준비물 챙김</span>}
        {replies > 0 && <span className="chip blue">답장 {replies}</span>}
        <span className="chev"><Chev /></span>
      </Link>
    );
  })}</>;
}

export function PastRow({ date, today, closed }: { date: string; today?: boolean; closed?: boolean }) {
  const q = useNotes(date);
  const { search } = useLocation();
  if (closed && !q.data?.some((x) => x.sent_at) && !(q.isError && !q.data)) return null; /* 쉬는 날은 보낸 알림장이 있을 때만 보인다 */
  if (q.isLoading) return <div className="li"><p className="m">{dayLong(date)} · 불러오는 중</p></div>;
  if (q.isError && !q.data) return <button type="button" className="li" onClick={() => void q.refetch()}>{dayLong(date)} · 다시 불러오기</button>;
  const n = q.data ?? [];
  const sent = n.filter((x) => x.sent_at).length;
  const replied = n.filter((x) => (x.replies?.length ?? 0) > 0).length;
  const m = today && !sent ? (n.length ? "보내기 전" : "쓰기 전") : !n.length ? "알림장 없음" : sent < n.length ? `${n.length - sent}명 보내기 전` : ""; /* 다 보냈으면 날짜만 */
  const body = <div className="f1"><p className="t">{dayLong(date)}</p>{m && <p className="m num">{m}</p>}</div>;
  if (today && !sent) return <div className="li">{body}</div>; /* 보내기 전 오늘 알림장은 '오늘 알림장' 흐름에서 본다 */
  return (
    <Link to={`/teacher/notes/history?date=${date}`} state={{ past: search }} className="li">
      {body}
      {replied > 0 && <span className="chip blue">답장 {replied}</span>}
      <span className="chev"><Chev /></span>
    </Link>
  );
}

export function PastList() {
  const { today } = thisWeek();
  const [q, setQ] = useSearchParams();
  const asked = Math.min(Math.max(Math.floor(Number(q.get("n"))) || PAGE, PAGE), 60); /* 펼친 날 수는 주소에 둬서 들어갔다 나와도 이어진다 */
  /* 쉬는 날은 서버의 원 일정(closed_days)이 기준이다. 60일씩 끊어 읽고, 못 읽은 구간은 주말만 뺀다 */
  const spans = Array.from({ length: spanOf(asked) }, (_, i) => i);
  const cal = useQueries({ queries: spans.map((i) => calendarQuery(minus(today, (i + 1) * SPAN), minus(today, i * SPAN + 1))) });
  const wait = cal.findIndex((c) => c.isPending);
  const read = wait < 0 ? spans.length : wait;
  const days = daysBefore(today, asked, read * SPAN, new Set(cal.slice(0, read).flatMap((c) => c.data?.closed_days ?? [])));
  const more = () => setQ((p) => { p.set("n", String(asked + PAGE)); return p; }, { replace: true });
  const fromAll = q.get("from") === "all"; /* 전체 메뉴에서 들어오면 전체로 돌아간다(12/21: 오늘 알림장과 따로) */
  return (
    <>
      <Head back={fromAll ? "전체" : "오늘 알림장"} to={fromAll ? "/teacher/all" : "/teacher/notes"} title="보낸 알림장" sub="" />
      <main className="main">
        <p className="gt">오늘</p>
        <section className="card flush"><div className="list"><PastRow date={today} today /></div></section>
        <p className="gt">지난 알림장</p>
        {days.length > 0 && <section className="card flush"><div className="list">{days.map((d) => <PastRow key={d.date} {...d} />)}</div></section>}
        {wait >= 0 ? <p className="cap" role="status">불러오고 있어요</p> : asked < 60 && <button type="button" className="btn gray" onClick={more}>더 보기</button>}
      </main>
    </>
  );
}

/** 아이별 보낸 알림장. GET /daily-notes?date&classroom_id 중 이 아이 것(NoteView): content.items(NoteLine), photos, sent_at. 식사는 식단표·급식 사진 */
export function SentOne() {
  const { childId = "" } = useParams();
  const from = (useLocation().state as { back?: { to: string; label: string } } | null)?.back; /* 받은함 글에서 왔으면 그 글로 돌아간다 */
  const [q] = useSearchParams();
  const { today } = thisWeek();
  const day = q.get("date") ?? today;
  const cls = useClassId();
  const kids = useKids().data ?? [];
  const name = kids.find((k) => k.id === childId)?.display_name ?? "";
  const notes = useNotes(day);
  const note = notes.data?.find((n) => n.child_id === childId);
  const difference = note ? noteDifferences(note, sharedNote((notes.data ?? []).filter((n) => n.status === "sent"))) : null;
  const own = receivedLines(difference?.content.items ?? []);
  const ownPhotos = difference?.photos ?? [];
  const [correcting, setCorrecting] = useState<string | null>(null);
  const sentAt = note?.sent_at ? hmKST(note.sent_at) : null;
  return (
    <>
      <Head back={from?.label ?? "보낸 알림장"} to={from?.to ?? `/teacher/notes/history${q.get("date") ? `?date=${day}` : ""}`} title={`${name} 알림장`} sub={[dayLong(day), note && (sentAt ? `${sentAt}에 보냄` : "아직 안 보냄")].filter(Boolean).join(" · ")} />
      <main className="main">
        {notes.isError && !notes.data ? (
          <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void notes.refetch()} />
        ) : !notes.isLoading && !note ? (
          <OnState title="이 날 알림장이 없어요" />
        ) : note && (
          <>
            {/* 사진·반 활동·식단·준비물은 날짜별 화면의 반 공통 내용에 있다. 여기는 이 아이에게만 간 글만(12/29 성주).
                정정해서 이 아이만 달라진 공통 줄은 공통 내용에 없으므로 여기 남는다 */}
            {ownPhotos.length > 0 && <NotePics photos={ownPhotos} />}
            {own.length ? <NoteBody items={own} child={name} date={note.note_date} /> : !ownPhotos.length && <section className="card nbody"><div><p className="npart-k">반 공통 내용만 보냈어요</p><p className="npart-v">{name} 이야기나 보호자 요청은 들어가지 않았어요.</p></div></section>}
            {!!note.replies?.length && <Replies list={note.replies} name={name} />}
            {note.corrected_at && <p className="fn num" style={{ padding: "0 4px" }}>{mdText(note.corrected_at)} {hm(note.corrected_at)}에 정정했어요</p>}
            {note.status === "sent" && (
              <button type="button" className="btn gray" onClick={() => setCorrecting(note.id)}>보낸 내용 정정하기</button>
            )}
            {note.id === correcting && <NoteCorrectSheet note={note} child={name} others={kids.filter((k) => k.id !== childId).map((k) => k.display_name)} onClose={() => setCorrecting(null)} cid={cls} date={day} />}
          </>
        )}
      </main>
    </>
  );
}

/** 보호자 답장. 여기서는 오간 글을 보여 주기만 하고, 답은 받은함에서 한다(12/28 성주).
 *  보낸 답은 받은함 대화창과 같은 말풍선으로 붙인다. 끝남 판단은 domain/status.ts(isNoteReplyDone)를 쓴다 */
const sentWhen = (iso: string) => `${dayWord(iso)} ${hm(iso)}`;
function Replies({ list, name }: { list: NoteReply[]; name: string }) {
  return (
    <section className="card" style={{ flex: "none", gap: 12 }}>
      <p className="hl">보호자 답장 {list.length}</p>
      <div className="talks">{list.map((r) => <ReplyThread key={r.request_id} reply={r} name={name} />)}</div>
    </section>
  );
}

function ReplyThread({ reply, name }: { reply: NoteReply; name: string }) {
  const q = useRequest(reply.request_id); /* 알림장 응답에는 보호자 글만 있어서 우리가 보낸 답은 요청 상세의 대화에서 읽는다 */
  const done = reply.reply_done ?? isNoteReplyDone(reply.status);
  /* 인사처럼 알려 주기만 한 글은 서버가 확인 대기로 두고 받은함 카드를 만들지 않는다. 카드가 없는 것을 확인했을 때만 버튼 대신 알린다 */
  const waiting = reply.status === "awaiting_review";
  const cards = useCardsOf(waiting ? [reply.request_id] : []);
  const noCard = waiting && !!cards.data && !cards.data.has(reply.request_id);
  const said = [...(q.data?.messages ?? [])].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) || a.id - b.id);
  const answered = said.some((m) => m.sender_role !== "parent");
  const lines = said.length ? said : [{ id: 0, sender_type: "user" as const, sender_role: "parent" as const, body: reply.body, created_at: reply.created_at }];
  return (
    <div className="talk">
      {lines.map((m) => {
        const side = m.sender_role === "parent" ? "p" : m.sender_type === "agent" ? "a" : "t";
        return (
          <div key={m.id} className={`turn${side === "p" ? "" : " r"}`}>
            <Who side={side} child={name} />
            <div className="turn-b">
              <div className={`bub ${side === "p" ? "in" : side === "a" ? "auto" : "me"}`}>{m.body}</div>
              <time className="meta num">{sentWhen(m.created_at)}</time>
            </div>
          </div>
        );
      })}
      {done && reply.status !== "rejected" && !answered && (q.isError
        ? <LoadFailLine text="보낸 답장을 불러오지 못했어요" onRetry={() => void q.refetch()} />
        : q.data && <p className="cap">처리를 마쳤어요</p>)}
      {/* 취소·거절은 한 번 정해지면 바뀌지 않으니, 상세에서 끝난 글로 읽은 뒤에는 다시 읽는 중에도 그대로 보인다 */}
      {reply.status === "rejected" && (q.data?.request.status === "rejected"
        ? <p className="cap">{isCancelled(q.data.request) ? "취소된 글이에요" : "거절한 글이에요"}</p>
        : q.isError && <LoadFailLine text="보낸 답장을 불러오지 못했어요" onRetry={() => void q.refetch()} />)}
      {noCard && <p className="cap">받은함에 따로 답할 글이 없어요</p>}
      {!done && !noCard && (
        <div className="talk-next">
          <span className="cap">아직 답하지 않았어요</span>
          <OpenReplyCard requestId={reply.request_id} />
        </div>
      )}
    </div>
  );
}

function OpenReplyCard({ requestId }: { requestId: string }) {
  const navigate = useNavigate();
  const find = useMutation({
    /* 문의만 찾지 않고 받은함 전체에서 찾는다. 상담·민원으로 나뉘거나 그 사이 답한 글이어도 열린다 */
    mutationFn: async () => (await findCardsOf([requestId])).get(requestId)?.id ?? null,
    onSuccess: (id) => { if (id) navigate(`/teacher/inbox/${id}`); },
  });
  return (
    <div className="col" style={{ gap: 4 }}>
      <button type="button" className="btn gray sm" disabled={find.isPending} onClick={() => find.mutate()}>
        {find.isPending ? "답장 찾는 중" : "받은함에서 답하기"}
      </button>
      {find.isSuccess && !find.data && <p className="cap" role="status">받은함에서 이 답장을 아직 찾지 못했어요.</p>}
      {find.isError && <Fail>받은함을 불러오지 못했어요. 다시 눌러 주세요.</Fail>}
    </div>
  );
}

function NotePhotoImg({ url, alt }: { url: string; alt: string }) {
  const src = usePhotoUrl(url).data;
  return src ? <img src={src} alt={alt} className="pic" /> : null;
}

/** 모든 가정이 받는 반 공통 내용. 보내기 전 미리보기와 보낸 알림장이 같이 쓴다.
 *  접지 않고 사진과 글을 처음부터 모두 보인다(12/29 성주).
 *  활동 사진은 사진마다 받는 아이가 정해져 있어(서버 audience·hidden), 모두가 받지 않으면 몇 명인지 적는다 */
export function CommonNote({ note, notes }: { note: Pick<Note, "content" | "note_date"> | null; notes: Pick<Note, "photos">[] }) {
  const photos = [...new Map(notes.flatMap((n) => n.photos ?? []).map((p) => [p.photo_id, p])).values()];
  if (!note || (!note.content.items.length && !photos.length)) return null;
  const got = (id: string) => notes.filter((n) => n.photos?.some((p) => p.photo_id === id)).length;
  return (
    <>
      <p className="gt">반 공통 내용</p>
      <NotePics photos={photos} cap={(id) => (got(id) < notes.length ? `이 사진을 받는 아이 ${got(id)}명` : null)} />
      <NoteBody items={receivedLines(note.content.items)} date={note.note_date} />
    </>
  );
}

/** 그날 급식 참고 사진 1장. 보호자 알림장의 식단 줄에 붙는 것과 같다. 없으면 아무것도 그리지 않는다 */
function MealPhotoOf({ date }: { date: string }) {
  const p = useMealPhotos(date, date).data?.find((x) => x.meal_date === date);
  return p ? <div style={{ marginTop: 8 }}><NotePhotoImg url={p.file_url} alt={p.main_dish ? `급식 사진: ${p.main_dish}` : "급식 사진"} /></div> : null;
}

/** 활동 사진은 글 카드 밖 맨 위에 폭 가득(캔버스 P4·DS3, 12/29 성주) */
function NotePics({ photos, cap }: { photos?: Note["photos"]; cap?: (id: string) => string | null }) {
  return <>{photos?.map((p) => {
    const c = cap?.(p.photo_id);
    return <figure key={p.photo_id} className="npic"><NotePhotoImg url={p.file_url} alt={p.caption || "활동 사진"} />{c && <figcaption className="cap num">{c}</figcaption>}</figure>;
  })}</>;
}

/** 알림장 글 카드: 작은 회색 이름 + 글, 항목 사이는 가는 줄. 투약·하원은 한 묶음(캔버스 P4·DS3, 12/29 성주) */
export function NoteBody({ items, child, date }: { items: Note["content"]["items"]; child?: string; date?: string }) {
  if (!items.length) return null;
  return (
    <section className="card nbody">
      {noteSections(items).map((lines, i) => {
        const l = lines[0];
        const from = l.source?.type === "document" ? l.source.document_title : null;
        return (
          <div key={l.key + i}>
            <p className="npart-k">{receivedLabel(l, child)}</p>
            {isCareLine(l) ? <CareLines items={lines} /> : <p className="npart-v">{noMd(l.value)}</p>}
            {l.key === "meal" && !l.meal_photo_hidden && date && <MealPhotoOf date={date} />}
            {from && <p className="cap" style={{ marginTop: 4 }}>{from}에서</p>}
          </div>
        );
      })}
    </section>
  );
}

/** 보내기 전 미리보기에서 아이별로 다른 내용 */
export function NotePreview({ note }: { note: Pick<Note, "content" | "photos"> }) {
  return <><NotePics photos={note.photos} /><NoteBody items={receivedLines(note.content.items)} /></>;
}
