import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { OnState, LoadFail, LoadFailLine, Fail } from "./OnState";
import { Back, Chev } from "./Icons";
import { useState } from "react";
import { useMutation, useQueries, useQuery } from "@tanstack/react-query";
import { calendarQuery } from "@/api/staff";
import { api, ApiError } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { useNotes as useClassNotes } from "@/api/notes";
import { CorrectSheet } from "@/features/notes/CorrectSheet";
import { COMMON_KEYS, type DailyNote, type NoteReply } from "@/domain/notes";
import { dayLong, Face, thisWeek, useClassId, useKids } from "./media";
import { AddAfterSend } from "./RevisionV2";
import { PAGE, SPAN, daysBefore, spanOf } from "./pastDays";
import { hm, mdText } from "./when";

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
const minus = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) - n * 86_400_000).toISOString().slice(0, 10);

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
/** 아이 줄 설명: 그 아이에게만 들어간 줄 이름으로. 없으면 '반 활동만' (보낸 시각보다 이게 중요, 12/21) */
export const whatWent = (items: { key: string; label: string }[]) => {
  const own = [...new Set(items.filter((l) => !COMMON_KEYS.includes(l.key)).map((l) => l.label))];
  return own.length ? ["반 활동", ...own].join(", ") : "반 활동만";
};

/** 날짜별 보낸 알림장(12/21 프로토타입 '지난 알림장' 기준): 모든 가정이 받은 공통 알림장 한 장 + 아이별로 다른 줄만 펼쳐 보기.
 *  공통 줄은 서버와 같은 기준(day·supplies·meal), 그 밖(아이 메모·돌봄·보호자 요청)은 아이별 줄 */
/* 12/23 발송 결과(GET .../delivery)와 다시 보내기(POST .../delivery/retry). 앱 알림이 안 갔거나 가는 중일 때만 띠를 띄운다 */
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
  const { failed_count: failed, pending_count: pending, retryable_count: can } = q.data;
  if (!failed && !pending && !msg) return null;
  return (
    <section className="card" aria-label="앱 알림 발송 결과" style={{ gap: 8 }}>
      <div className="row" style={{ gap: 10, alignItems: "center" }}>
        <div className="f1" style={{ minWidth: 0 }} role="status">
          <p className="hl">{failed ? `앱 알림이 안 간 보호자 ${failed}명` : pending ? `앱 알림 보내는 중 ${pending}명` : "앱 알림을 모두 보냈어요"}</p>
          <p className="fn" style={{ marginTop: 2 }}>{msg || (failed ? (can ? "알림장은 앱에 들어가 있어요. 알림만 다시 보낼 수 있어요." : "지금은 다시 보낼 수 없어요. 보호자께 직접 알려 주세요.") : "끝나면 여기에서 결과를 알려 드려요.")}</p>
        </div>
        {failed > 0 && can > 0 && <button type="button" className="btn pri sm" style={{ flex: "none" }} disabled={retry.isPending} onClick={() => { setMsg(""); retry.mutate(); }}>{retry.isPending ? "보내는 중" : "다시 보내기"}</button>}
      </div>
    </section>
  );
}

export function SentList() {
  const [q] = useSearchParams();
  const { sentCount, past } = (useLocation().state as { sentCount?: number; past?: string } | null) ?? {}; /* past: 지난 알림장에서 펼쳐 둔 주소. 돌아가면 그만큼 다시 보인다 */
  const { today } = thisWeek();
  const date = q.get("date") ?? today;
  const notes = useNotes(date);
  const kids = useKids();
  const [f, setF] = useState<"all" | "reply" | "unsent">("all");
  const [find, setFind] = useState("");
  const [adding, setAdding] = useState(false);
  const list = notes.data ?? [];
  const sent = list.filter((n) => n.sent_at).length;
  const replied = list.filter((n) => (n.replies?.length ?? 0) > 0).length;
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  const common = sharedNote(list.filter((note) => note.status === "sent"));
  const deliveryInput = list.find((n) => n.sent_at && n.input_id)?.input_id;
  const shown = list
    .filter((n) => (f === "reply" ? (n.replies?.length ?? 0) > 0 : f === "unsent" ? !n.sent_at : true))
    .filter((n) => !find.trim() || (kid(n.child_id)?.display_name ?? "").includes(find.trim()))
    .sort((a, b) => Number((b.replies?.length ?? 0) > 0) - Number((a.replies?.length ?? 0) > 0) || Number(!!a.sent_at) - Number(!!b.sent_at));
  return (
    <>
      <Head back="보낸 알림장" to={`/teacher/notes/past${past ?? ""}`} title={`${dayLong(date).replace(/ [월화수목금토일]요일$/, "")} 알림장`} sub={replied ? `보호자 답장 ${replied}` : ""} />
      <main className="main">
        {!!sentCount && <p className="hl" role="status">알림장을 {sentCount}명에게 보냈어요</p>}
        {date === today && sent > 0 && (
          <button type="button" className="card" onClick={() => setAdding(true)} style={{ width: "100%", textAlign: "left", padding: "12px 14px", display: "flex", flexDirection: "row", alignItems: "center", gap: 10 }}>
            <div className="f1" style={{ minWidth: 0 }}>
              <p className="t" style={{ fontSize: 15 }}>보낸 뒤 활동 더하기</p>
              <p className="m" style={{ marginTop: 2 }}>보낸 알림장 뒤에 더한 활동을 붙여요. 확인하기 전까지 보낸 알림장은 그대로예요.</p>
            </div>
            <span className="chev"><Chev /></span>
          </button>
        )}
        {adding && <AddAfterSend date={date} onClose={() => setAdding(false)} />}
        {deliveryInput && <DeliveryBand inputId={deliveryInput} />}
        {notes.isError && !notes.data ? (
          <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void notes.refetch()} />
        ) : !notes.isLoading && list.length === 0 && <p className="cap">이 날 알림장이 없어요</p>}
        {common && (common.content.items.length > 0 || !!common.photos?.length) && (
          <>
            <p className="gt" style={{ fontSize: 16 }}>모든 가정에 공통으로 보낸 내용</p>
            <NotePreview note={common} />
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
              <div style={{ padding: "12px 16px 4px" }}><input data-nodraft="" className="srch" style={{ width: "100%", background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} placeholder="아이 이름으로 찾기" value={find} onChange={(e) => setFind(e.target.value)} aria-label="아이 이름으로 찾기" /></div>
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

/** 아이별 알림장 줄(보낸 직후·날짜별 화면 공통, 12/21): 무엇이 들어갔는지 + 펼치면 그 아이에게만 간 줄과 보호자 답장.
 *  반 활동만 + 답장 없음이면 누르지 않는 줄 */
function KidNoteRows({ list, date, common }: { list: Note[]; date: string; common: Note | null }) {
  const kids = useKids();
  const [open, setOpen] = useState<string | null>(null);
  const kid = (id: string) => kids.data?.find((k) => k.id === id);
  return <>{list.map((n) => {
                  const k = kid(n.child_id);
                  const difference = noteDifferences(n, common);
                  const mine = difference.content.items;
                  const on = open === n.id;
                  const m = n.sent_at ? whatWent(n.content?.items ?? []) : STATUS[n.status]; /* 12/21: 보낸 시각 대신 무엇이 들어갔는지 */
                  if (!n.sent_at) return (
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
                        {n.supplies_checked_at && <span className="chip">준비물 챙김</span>}
                        {(n.replies?.length ?? 0) > 0 && <span className="chip blue">답장 {(n.replies?.length ?? 0)}</span>}
                        <span className="chev" style={{ transform: on ? "rotate(90deg)" : undefined }}><Chev /></span>
                      </button>
                      {on && (
                        <div style={{ padding: "0 16px 14px 70px", display: "flex", flexDirection: "column", gap: 10 }}>
                          {mine.map((l, i) => <Part key={l.key + i} k={l.label} v={l.value} />)}
                          {difference.photos?.map((photo) => <NotePhotoImg key={photo.photo_id} url={photo.file_url} alt={photo.caption ?? "활동 사진"} />)}
                          {!!n.replies?.length && <Replies list={n.replies} name={k?.display_name ?? ""} />}
                          <Link to={`/teacher/notes/history/${n.child_id}?date=${date}`} className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>보호자가 받은 알림장 전체 보기</Link>
                        </div>
                      )}
                    </div>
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
        <p className="gt" style={{ fontSize: 16 }}>오늘</p>
        <section className="card flush"><div className="list"><PastRow date={today} today /></div></section>
        <p className="gt" style={{ fontSize: 16 }}>지난 알림장</p>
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
  const name = useKids().data?.find((k) => k.id === childId)?.display_name ?? "";
  const notes = useNotes(day);
  const note = notes.data?.find((n) => n.child_id === childId);
  const [correcting, setCorrecting] = useState<string | null>(null);
  const sentAt = note?.sent_at ? new Date(Date.parse(note.sent_at) + 9 * 3600_000).toISOString().slice(11, 16) : null;
  return (
    <>
      <Head back={from?.label ?? "보낸 알림장"} to={from?.to ?? `/teacher/notes/history${q.get("date") ? `?date=${day}` : ""}`} title={`${name} 알림장`} sub={[dayLong(day), note && !sentAt ? "아직 안 보냄" : ""].filter(Boolean).join(" · ")} />
      <main className="main">
        {notes.isError && !notes.data ? (
          <LoadFail title="알림장을 불러오지 못했어요" onRetry={() => void notes.refetch()} />
        ) : !notes.isLoading && !note ? (
          <OnState title="이 날 알림장이 없어요" />
        ) : note && (
          <>
            <NotePreview note={note} />
            <SuppliesCheck note={note} />
            {!!note.replies?.length && <Replies list={note.replies} name={name} />}
            {note.status === "sent" && (
              <button type="button" className="btn gray" onClick={() => setCorrecting(note.id)}>보낸 내용 정정하기</button>
            )}
            {note.id === correcting && <CorrectSheet note={note} open onClose={() => setCorrecting(null)} cid={cls} date={day} />}
          </>
        )}
      </main>
    </>
  );
}

/** 보호자가 [챙겼어요]를 누른 시각(supplies_checked_at). 누르지 않았다고 챙기지 않은 것은 아니라서 그렇게 적지 않는다.
 *  정정해도 서버가 이 시각을 지우지 않으므로, 정정하기 전에 누른 것이면 그렇다고 알린다 */
function SuppliesCheck({ note }: { note: Note }) {
  if (!note.sent_at || !note.content.items.some((l) => l.key === "supplies" && l.value.trim())) return null;
  const at = note.supplies_checked_at;
  return (
    <section className="card" style={{ flex: "none", gap: 4 }}>
      <p className="hl">준비물</p>
      <p className="fn num">{at ? `보호자가 ${mdText(at)} ${hm(at)}에 챙겼다고 눌렀어요.` : "보호자가 '챙겼어요'를 누르면 여기에 보여요."}</p>
      {at && note.corrected_at && Date.parse(note.corrected_at) > Date.parse(at) && <p className="cap">알림장을 정정하기 전에 누른 거예요.</p>}
    </section>
  );
}

/** 보호자 답장. 답한 뒤(sent_or_booked·completed)는 '답장함', 그 전은 받은함에서 답하도록 안내 */
const DONE = ["sent_or_booked", "completed"];
function Replies({ list, name }: { list: NoteReply[]; name: string }) {
  return (
    <section className="card" style={{ flex: "none", gap: 10 }}>
      <p className="hl">보호자 답장 {list.length}</p>
      {list.map((r) => {
        const done = DONE.includes(r.status);
        return (
          <div key={r.request_id} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <p className="cap">{name} 보호자</p>
            <div className="bub in" style={{ background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)", maxWidth: "100%" }}>{r.body}</div>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <span className="cap">{done ? "답장했어요" : "아직 답하지 않았어요"}</span>
              {!done && <OpenReplyCard requestId={r.request_id} />}
            </div>
          </div>
        );
      })}
    </section>
  );
}

function OpenReplyCard({ requestId }: { requestId: string }) {
  const navigate = useNavigate();
  const find = useMutation({
    mutationFn: async () => {
      let page = 1;
      while (true) {
        const result = await api<{ items: { id: string; request_id: string | null }[]; total: number; size: number }>(
          `/api/v1/cards?request_type=inquiry&page=${page}&size=100`
        );
        const match = result.items.find((card) => card.request_id === requestId);
        if (match) return match.id;
        if (!result.items.length || !result.size || page * result.size >= result.total) return null;
        page += 1;
      }
    },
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

function Part({ k, v }: { k: string; v: string }) {
  return <div><span className="chip">{k}</span><p style={{ marginTop: 6, fontSize: 15, whiteSpace: "pre-line" }}>{v}</p></div>;
}

/** 보호자가 받는 알림장 모습(대표 사진과 서버에 저장된 본문). 보낸 알림장과 보내기 전 미리 보기가 같이 쓴다 */
export function NotePreview({ note }: { note: Pick<Note, "content" | "photos"> }) {
  return (
    <section className="card" style={{ padding: 0, overflow: "hidden", flex: "none" }}>
      <div style={{ padding: 14, display: "flex", flexDirection: "column", gap: 12 }}>
        {note.photos?.map((photo) => <NotePhotoImg key={photo.photo_id} url={photo.file_url} alt={photo.caption ?? "활동 사진"} />)}
        {note.content.items.map((line, i) => <Part key={line.key + i} k={line.label} v={line.value} />)}
      </div>
    </section>
  );
}
