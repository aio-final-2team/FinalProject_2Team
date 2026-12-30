/* 학부모 v2 · 반 모임(12/25 성주 F22: 시간 순서도 없고 다 나열이라 같은 내용처럼 보임).
   팀 화면 ClassCommunity의 모임과 같은 API·같은 기능만 쓰고, 보여 주는 순서와 묶음만 바꾼다.
   - 위에서부터 다가오는 모임(정한 시각이 가까운 순) → 시간 고르는 중(첫 후보가 가까운 순) → 지난 모임·취소한 모임(접기)
   - 정한 모임은 날짜를 왼쪽에 크게, 시각은 16:00 꼴로. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "@/api/client";
import { kstDate, kstDay } from "@/api/staff";
import { useToast } from "@/components/Toast";
import { BState } from "./BState";
import { Ic } from "./ParentV2Layout";
import { hm, md } from "./data";
import { useOnce } from "./once";

type Slot = { id: string; start_at: string; end_at: string };
type Meetup = { id: string; organizer_id: string; title: string; place: string; status: "open" | "fixed" | "cancelled"; fixed_slot_id: string | null; slots: Slot[]; my_attendance?: Attendance | null; attendance_count: number; attendees: string[]; notice: string | null };
type Attendance = "yes" | "no";
type Input = { title: string; place: string; date_from: string; date_to: string; duration_minutes: number; preference: "weekday_evening" | "weekend_day" };

const empty = (): Input => ({ title: "", place: "", date_from: "", date_to: "", duration_minutes: 60, preference: "weekend_day" });
const LENGTHS = [[30, "30분"], [60, "1시간"], [90, "1시간 30분"], [120, "2시간"], [180, "3시간"]] as const;
const WD = "일월화수목금토";
const wd = (d: string) => WD[new Date(`${d}T12:00:00Z`).getUTCDay()];
const over = (s: Slot) => Date.parse(s.end_at) <= Date.now();
const fixedSlot = (m: Meetup) => m.slots.find((s) => s.id === m.fixed_slot_id);
const span = (s: Slot) => `${hm(s.start_at)}~${hm(s.end_at)}`;
const slotText = (s: Slot) => { const d = kstDay(s.start_at); return `${md(d)} (${wd(d)}) ${span(s)}`; };
const byStart = (a?: Slot, b?: Slot) => (a?.start_at ?? "9").localeCompare(b?.start_at ?? "9");
const firstLeft = (m: Meetup) => [...m.slots].sort(byStart).find((s) => !over(s));

/** 정한 시각이 지났거나, 정하지 못한 채 후보가 모두 지났거나, 취소한 모임은 지난 것으로 */
function split(items: Meetup[]) {
  const isPast = (m: Meetup) => { const s = fixedSlot(m); return m.status === "cancelled" || (m.status === "fixed" ? !!s && over(s) : m.slots.length > 0 && m.slots.every(over)); };
  const last = (m: Meetup) => (fixedSlot(m) ?? [...m.slots].sort(byStart)[m.slots.length - 1])?.start_at ?? "";
  return {
    coming: items.filter((m) => m.status === "fixed" && !isPast(m)).sort((a, b) => byStart(fixedSlot(a), fixedSlot(b))),
    open: items.filter((m) => m.status === "open" && !isPast(m)).sort((a, b) => byStart(firstLeft(a), firstLeft(b))),
    past: items.filter(isPast).sort((a, b) => last(b).localeCompare(last(a))),
  };
}

export function MeetupsV2({ classroomId, viewerId, targetId }: { classroomId: string; viewerId?: string; targetId?: string | null }) {
  const qc = useQueryClient();
  const toast = useToast();
  const key = ["class-meetups", classroomId];
  const url = `/api/v1/classrooms/${encodeURIComponent(classroomId)}/meetups`;
  const q = useQuery({ queryKey: key, queryFn: () => api<{ items: Meetup[] }>(url) });
  const [writing, setWriting] = useState(false);
  const [v, setV] = useState<Input>(empty);
  const [formErr, setFormErr] = useState("");
  const once = useOnce();
  const [more, setMore] = useState(false);
  const create = useMutation({
    mutationFn: (body: Input) => api<Meetup>(url, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (item) => {
      qc.setQueryData<{ items: Meetup[] }>(key, (c) => ({ items: [item, ...(c?.items ?? []).filter((x) => x.id !== item.id)] }));
      void qc.invalidateQueries({ queryKey: key, exact: true });
      setV(empty()); setWriting(false); setFormErr("");
      toast({ kind: "ok", title: "모임을 열었어요", sub: item.slots.length ? "후보 시간을 확인해 주세요" : undefined });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const title = v.title.trim(), place = v.place.trim();
    const days = (Date.parse(`${v.date_to}T00:00:00Z`) - Date.parse(`${v.date_from}T00:00:00Z`)) / 86400000;
    if (!title || !place || !Number.isInteger(days) || days < 0 || days >= 14) { setFormErr("이름과 장소를 적고, 날짜는 14일 이내로 골라 주세요."); return; }
    setFormErr("");
    once(() => create.mutate({ ...v, title, place }));
  };
  const target = q.data?.items.find((m) => m.id === targetId);
  const focus = useRef<HTMLDivElement>(null);
  useEffect(() => { if (target) focus.current?.scrollIntoView({ block: "center" }); }, [target]);
  const g = split((q.data?.items ?? []).filter((m) => m.id !== targetId));
  const cards = (ms: Meetup[]) => ms.map((m) => <MeetupCard key={m.id} m={m} listKey={key} mine={!!viewerId && m.organizer_id === viewerId} />);

  return (
    <section className="meets" aria-label="반 모임">
      {target && <div ref={focus} tabIndex={-1} aria-label="알림의 모임"><h2 className="sec">알림의 모임</h2>{split([target]).past.length ? <PastRow m={target} /> : cards([target])}</div>}
      {targetId && !q.isPending && !q.isError && !target && <p role="alert">지워졌거나 지금은 볼 수 없는 모임이에요.</p>}
      {!writing ? <button type="button" className="btn primary wide" onClick={() => setWriting(true)}>{Ic.plus}모임 열기</button> : (
        <form className="card mform" onSubmit={submit}>
          <div className="between"><h3>모임 열기</h3><button type="button" className="textbtn" onClick={() => { setWriting(false); setFormErr(""); }}>접기</button></div>
          <label>모임 이름<input required maxLength={100} value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} placeholder="예: 주말 공원 모임" /></label>
          <label>장소<input required maxLength={300} value={v.place} onChange={(e) => setV({ ...v, place: e.target.value })} placeholder="예: 중앙공원 입구" /></label>
          <div className="mform-2">
            <label>시작 날짜<input required type="date" min={kstDate(0)} value={v.date_from} onChange={(e) => setV({ ...v, date_from: e.target.value })} /></label>
            <label>마지막 날짜<input required type="date" min={v.date_from || kstDate(0)} value={v.date_to} onChange={(e) => setV({ ...v, date_to: e.target.value })} /></label>
          </div>
          <div role="group" aria-label="모임 길이"><p>모임 길이</p><div className="chips">{LENGTHS.map(([n, t]) => <button key={n} type="button" className={`chip${v.duration_minutes === n ? " on" : ""}`} aria-pressed={v.duration_minutes === n} onClick={() => setV({ ...v, duration_minutes: n })}>{t}</button>)}</div></div>
          <div role="group" aria-label="원하는 시간대"><p>원하는 시간대</p><div className="chips">{([["weekend_day", "주말 낮"], ["weekday_evening", "평일 저녁"]] as const).map(([k, t]) => <button key={k} type="button" className={`chip${v.preference === k ? " on" : ""}`} aria-pressed={v.preference === k} onClick={() => setV({ ...v, preference: k })}>{t}</button>)}</div></div>
          <p className="small">원 행사와 하원 시간을 피해 가능한 시간을 3개까지 보여 드려요.</p>
          <button type="submit" className="btn primary wide" disabled={create.isPending}>{create.isPending ? "여는 중" : "모임 열기"}</button>
          {formErr && <p className="err" role="alert">{formErr}</p>}
          {create.isError && !formErr && <p className="err" role="alert">{create.error instanceof ApiError && create.error.status === 422 ? create.error.message : "모임을 열지 못했어요. 쓴 내용은 그대로 있어요. 다시 눌러 주세요."}</p>}
        </form>
      )}

      {q.isPending ? <div className="skel" style={{ height: 160 }} /> : q.isError ? (
        <BState face="sorry"><h3>모임을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => q.refetch()}>다시 불러오기</button></BState>
      ) : (
        <>
          {!g.coming.length && !g.open.length && !writing && <BState face="guide"><h3>{g.past.length ? "다가오는 모임이 없어요" : "아직 열린 모임이 없어요"}</h3></BState>}
          {g.coming.length > 0 && <section className="grp"><h2 className="sec">다가오는 모임 <span className="n">{g.coming.length}</span></h2>{cards(g.coming)}</section>}
          {g.open.length > 0 && <section className="grp"><h2 className="sec">시간 고르는 중 <span className="n">{g.open.length}</span></h2>{cards(g.open)}</section>}
          {g.past.length > 0 && (more ? (
            <section className="grp"><h2 className="sec">지난 모임</h2><div className="card rlist">{g.past.map((m) => <PastRow key={m.id} m={m} />)}</div></section>
          ) : <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 모임 {g.past.length}건</span>{Ic.chev}</button>)}
        </>
      )}
    </section>
  );
}

/** 지난 모임 한 줄: 할 수 있는 일이 없으니 무엇이었는지만 */
function PastRow({ m }: { m: Meetup }) {
  const s = fixedSlot(m);
  const end = m.status === "cancelled" ? "취소됨" : m.status === "fixed" ? `${m.attendance_count}명 참석` : "시간을 정하지 못했어요";
  return <div className="rrow r5 mpast"><span className="rmain"><span className="rtop"><span>{[s ? slotText(s) : null, m.place].filter(Boolean).join(" · ")}</span></span><b>{m.title}</b></span><span className="rside">{end}</span></div>;
}

function MeetupCard({ m, listKey, mine }: { m: Meetup; listKey: string[]; mine: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const answer = m.my_attendance;
  const [slot, setSlot] = useState("");
  const [askCancel, setAskCancel] = useState(false);
  const once = useOnce();
  const put = (u: Meetup) => qc.setQueryData<{ items: Meetup[] }>(listKey, (c) => c && { items: c.items.map((x) => (x.id === u.id ? u : x)) });
  const base = `/api/v1/class-meetups/${encodeURIComponent(m.id)}`;
  const rsvp = useMutation({
    mutationFn: (attendance: Attendance) => api<Meetup>(`${base}/rsvp`, { method: "PUT", body: JSON.stringify({ attendance }) }),
    onSuccess: (u, a) => { put(u); toast({ kind: "ok", title: a === "yes" ? "참석한다고 답했어요" : "못 간다고 답했어요" }); },
  });
  const fix = useMutation({
    mutationFn: (slot_id: string) => api<Meetup>(`${base}/fix`, { method: "POST", body: JSON.stringify({ slot_id }) }),
    onSuccess: (u) => { put(u); toast({ kind: "ok", title: "모임 시간을 정했어요" }); },
  });
  const cancel = useMutation({
    mutationFn: () => api<Meetup>(`${base}/cancel`, { method: "POST" }),
    onSuccess: (u) => { toast({ kind: "ok", title: "모임을 취소했어요" }); put(u); },
  });
  const s = fixedSlot(m);
  const left = m.slots.filter((x) => !over(x)).sort(byStart);
  const d = s && kstDay(s.start_at);
  return (
    <article className="card mcard">
      <div className="mcard-h">
        {d && <span className="mdate"><span>{Number(d.slice(5, 7))}월</span><b>{Number(d.slice(8, 10))}</b><span>{wd(d)}</span></span>}
        <div className="grow"><h3>{m.title}</h3><p className="muted">{[s && span(s), m.place].filter(Boolean).join(" · ")}</p></div>
        {mine && <span className="mmine">내가 연 모임</span>}
      </div>
      {!s && (left.length > 0 ? (
        mine ? (
          <fieldset className="mslots"><legend>모임 시간을 골라 주세요</legend>
            {left.map((x) => <label key={x.id} className={slot === x.id ? "on" : ""}><input type="radio" name={`slot-${m.id}`} checked={slot === x.id} onChange={() => setSlot(x.id)} />{slotText(x)}</label>)}
            <button type="button" className="btn primary wide" disabled={!slot || fix.isPending} onClick={() => once(() => fix.mutate(slot))}>{fix.isPending ? "정하는 중" : "이 시간으로 정하기"}</button>
            {fix.isError && <p className="err" role="alert">시간을 정하지 못했어요. 다시 눌러 주세요.</p>}
          </fieldset>
        ) : <div className="mslots"><p className="small">후보 시간</p><ul>{left.map((x) => <li key={x.id}>{slotText(x)}</li>)}</ul></div>
      ) : m.notice && <p className="muted">{m.notice}</p>)}
      <p className="mwho"><b>참석 {m.attendance_count}명</b>{m.attendees.length > 0 && <span>{m.attendees.join(", ")}</span>}</p>
      <div className="mrsvp" role="group" aria-label={`${m.title} 참석 답하기`}>
        {([["yes", "참석할게요"], ["no", "이번엔 어려워요"]] as const).map(([k, t]) => <button key={k} type="button" className={`btn ghost${answer === k ? " on" : ""}`} aria-pressed={answer === k} disabled={rsvp.isPending || !m.slots.length} onClick={() => { if (answer !== k) once(() => rsvp.mutate(k)); }}>{answer === k && Ic.check}{rsvp.isPending && rsvp.variables === k ? "답하는 중" : t}</button>)}
      </div>
      {rsvp.isError && <p className="err" role="alert">답을 저장하지 못했어요. 다시 눌러 주세요.</p>}
      {mine && (!askCancel ? <button type="button" className="textbtn mcancel" onClick={() => setAskCancel(true)}>모임 취소</button> : (
        <div className="drop" role="alertdialog" aria-label="모임 취소">
          <p>이 모임을 취소할까요?</p>
          <div className="row">
            <button type="button" className="btn ghost" style={{ flex: 1 }} disabled={cancel.isPending} onClick={() => setAskCancel(false)}>그대로 두기</button>
            <button type="button" className="btn danger" style={{ flex: 1 }} disabled={cancel.isPending} onClick={() => once(() => cancel.mutate())}>{cancel.isPending ? "취소하는 중" : "모임 취소"}</button>
          </div>
          {cancel.isError && <p className="err" role="alert" style={{ marginTop: 8 }}>모임을 취소하지 못했어요. 다시 눌러 주세요.</p>}
        </div>
      ))}
    </article>
  );
}
