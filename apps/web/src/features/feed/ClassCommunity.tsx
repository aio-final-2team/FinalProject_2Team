import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { Button } from "@/components/Button";
import { QueryState } from "@/components/QueryState";

type Missed = {
  post_count: number;
  summary: string[];
  status: "ok" | "empty" | "summary_failed";
  conflicts: { meetup_id: string; title: string; slot_id: string; start_at: string; end_at: string; events: { title: string }[] }[];
};
type Slot = { id: string; start_at: string; end_at: string };
type Meetup = {
  id: string;
  organizer_id: string;
  title: string;
  place: string;
  status: "open" | "fixed" | "cancelled";
  fixed_slot_id: string | null;
  slots: Slot[];
  attendance_count: number;
  attendees: string[];
  notice: string | null;
};
type Attendance = "yes" | "no";
type MeetupInput = {
  title: string;
  place: string;
  date_from: string;
  date_to: string;
  duration_minutes: number;
  preference: "weekday_evening" | "weekend_day";
};

const emptyMeetup = (): MeetupInput => ({
  title: "", place: "", date_from: "", date_to: "", duration_minutes: 60, preference: "weekend_day",
});

const MEETUP_STATUS = { open: "시간 고르는 중", fixed: "시간 확정", cancelled: "취소됨" };
const slotDate = new Intl.DateTimeFormat("ko-KR", {
  month: "long", day: "numeric", weekday: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Seoul",
});
const slotTime = new Intl.DateTimeFormat("ko-KR", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Seoul" });
const panel = "rounded-lg bg-card p-3 shadow-card";
const trigger = "cursor-pointer rounded-sm py-1 text-callout font-bold focus-visible:outline-2 focus-visible:outline-accent";

/** only="meetups": 반 모임만 펼친 채로 보여 준다(학부모 v2 피드의 반 모임 탭). 넘기지 않으면 기존과 같다 */
export function ClassCommunity({ classroomId, viewerId, only }: { classroomId: string; viewerId?: string; only?: "meetups" }) {
  const queryClient = useQueryClient();
  const [missedOpen, setMissedOpen] = useState(false);
  const [meetupsOpen, setMeetupsOpen] = useState(only === "meetups");
  const [creating, setCreating] = useState(false);
  const [newMeetup, setNewMeetup] = useState<MeetupInput>(emptyMeetup);
  const [formError, setFormError] = useState("");
  const [created, setCreated] = useState(false);
  const path = `/api/v1/classrooms/${encodeURIComponent(classroomId)}`;
  const missedKey = ["class-missed", classroomId];
  const missed = useQuery({
    queryKey: missedKey,
    queryFn: () => api<Missed>(`${path}/missed`),
    enabled: missedOpen,
  });
  const markRead = useMutation({
    mutationFn: () => api<{ read_at: string | null }>(`${path}/missed/read`, { method: "POST" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: missedKey, exact: true }),
  });
  const meetups = useQuery({
    queryKey: ["class-meetups", classroomId],
    queryFn: () => api<{ items: Meetup[] }>(`${path}/meetups`),
    enabled: meetupsOpen,
  });
  const createMeetup = useMutation({
    mutationFn: (body: MeetupInput) => api<Meetup>(`${path}/meetups`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
    onSuccess: (item) => {
      queryClient.setQueryData<{ items: Meetup[] }>(["class-meetups", classroomId], current => ({
        items: [item, ...(current?.items ?? []).filter(existing => existing.id !== item.id)],
      }));
      queryClient.invalidateQueries({ queryKey: ["class-meetups", classroomId], exact: true });
      setNewMeetup(emptyMeetup());
      setCreating(false);
      setCreated(true);
      setFormError("");
    },
  });
  const submitMeetup = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const title = newMeetup.title.trim();
    const place = newMeetup.place.trim();
    const days = (Date.parse(`${newMeetup.date_to}T00:00:00Z`) - Date.parse(`${newMeetup.date_from}T00:00:00Z`)) / 86400000;
    if (!title || !place || !Number.isInteger(days) || days < 0 || days >= 14) {
      setFormError("제목과 장소를 적고, 날짜는 14일 이내로 골라 주세요.");
      return;
    }
    setFormError("");
    createMeetup.mutate({ ...newMeetup, title, place });
  };

  const meetupBody = (
        <div className="mt-2 text-footnote">
          <Button type="button" size="sm" variant="tinted" onClick={() => { setCreating(!creating); setCreated(false); setFormError(""); }}>
            {creating ? "작성 닫기" : "모임 열기"}
          </Button>
          {created && <p role="status" className="mt-2 text-ink2">모임을 열었어요. 아래에서 후보 시간을 확인해 주세요.</p>}
          {creating && <form onSubmit={submitMeetup} className="mt-3 grid gap-3 rounded-md border border-line p-3">
            <label className="grid gap-1">모임 이름
              <input required maxLength={100} value={newMeetup.title} onChange={e => setNewMeetup({ ...newMeetup, title: e.target.value })} className="h-10 rounded-sm border border-line bg-card px-3 text-ink" placeholder="예: 주말 공원 모임" />
            </label>
            <label className="grid gap-1">장소
              <input required maxLength={300} value={newMeetup.place} onChange={e => setNewMeetup({ ...newMeetup, place: e.target.value })} className="h-10 rounded-sm border border-line bg-card px-3 text-ink" placeholder="예: 중앙공원 입구" />
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="grid gap-1">시작 날짜
                <input required type="date" value={newMeetup.date_from} onChange={e => setNewMeetup({ ...newMeetup, date_from: e.target.value })} className="h-10 min-w-0 rounded-sm border border-line bg-card px-2 text-ink" />
              </label>
              <label className="grid gap-1">마지막 날짜
                <input required type="date" min={newMeetup.date_from || undefined} value={newMeetup.date_to} onChange={e => setNewMeetup({ ...newMeetup, date_to: e.target.value })} className="h-10 min-w-0 rounded-sm border border-line bg-card px-2 text-ink" />
              </label>
            </div>
            <label className="grid gap-1">모임 길이
              <select value={newMeetup.duration_minutes} onChange={e => setNewMeetup({ ...newMeetup, duration_minutes: Number(e.target.value) })} className="h-10 rounded-sm border border-line bg-card px-3 text-ink">
                <option value={30}>30분</option><option value={60}>1시간</option><option value={90}>1시간 30분</option><option value={120}>2시간</option><option value={180}>3시간</option>
              </select>
            </label>
            <label className="grid gap-1">원하는 시간대
              <select value={newMeetup.preference} onChange={e => setNewMeetup({ ...newMeetup, preference: e.target.value as MeetupInput["preference"] })} className="h-10 rounded-sm border border-line bg-card px-3 text-ink">
                <option value="weekend_day">주말 낮</option><option value="weekday_evening">평일 저녁</option>
              </select>
            </label>
            <p className="text-ink2">원 일정과 하원 시간을 피해 가능한 시간 최대 3개를 보여 드려요.</p>
            {formError && <p role="alert" className="text-danger">{formError}</p>}
            {createMeetup.isError && <p role="alert" className="text-danger">모임을 열지 못했어요. 내용을 확인하고 다시 시도해 주세요.</p>}
            <Button type="submit" loading={createMeetup.isPending}>모임 열기</Button>
          </form>}
          <QueryState queries={[meetups]} skeleton={1} errorTitle="반 모임을 불러오지 못했어요">
            {meetups.data && (meetups.data.items.length > 0 ? <ul className="grid gap-2">
              {meetups.data.items.map((meetup) => <MeetupCard key={meetup.id} meetup={meetup} classroomId={classroomId} viewerId={viewerId} />)}
            </ul> : <p className="text-ink2">아직 열린 반 모임이 없어요.</p>)}
          </QueryState>
        </div>
  );
  if (only === "meetups") return <section aria-label="반 모임" className={panel}>{meetupBody}</section>;

  return (
    <section aria-label="우리 반 모아보기" className="mb-3 grid gap-2">
      <details className={panel} onToggle={(e) => setMissedOpen(e.currentTarget.open)}>
        <summary className={trigger}>놓친 이야기</summary>
        {missedOpen && <div className="mt-2 text-footnote">
          <QueryState queries={[missed]} skeleton={1} errorTitle="놓친 이야기를 불러오지 못했어요">
            {missed.data && (missed.data.post_count > 0 ? <>
              <p className="font-semibold">아직 보지 않은 글 {missed.data.post_count}개</p>
              {missed.data.summary.length > 0 && <ul className="mt-2 list-disc space-y-1 pl-4 text-ink2">
                {missed.data.summary.map((line, index) => <li key={index}>{line}</li>)}
              </ul>}
              {missed.data.status === "summary_failed" && <p className="mt-1 text-ink2">요약을 불러오지 못했어요. 아래에서 우리 반 글을 볼 수 있어요.</p>}
              <Button type="button" variant="tinted" className="mt-3" loading={markRead.isPending} disabled={missed.isFetching || missed.isError} onClick={() => markRead.mutate()}>다 봤어요</Button>
              {markRead.isError && <p role="alert" className="mt-2 text-danger">읽음으로 표시하지 못했어요. 다시 눌러 주세요.</p>}
            </> : <p className="text-ink2">아직 보지 않은 글이 없어요.</p>)}
            {missed.data && missed.data.conflicts.length > 0 && <div className="mt-3 rounded-md bg-tint p-3">
              <b>모임과 원 일정이 겹쳐요</b>
              <ul className="mt-2 grid gap-2">{missed.data.conflicts.map((conflict) => <li key={`${conflict.meetup_id}-${conflict.slot_id}`}>
                반 모임 ‘{conflict.title}’ {slotDate.format(new Date(conflict.start_at))}이 원 일정 ‘{conflict.events[0]?.title ?? "원 일정"}’과 겹쳐요.
              </li>)}</ul>
            </div>}
          </QueryState>
        </div>}
      </details>
      <details className={panel} onToggle={(e) => setMeetupsOpen(e.currentTarget.open)}>
        <summary className={trigger}>반 모임</summary>
        {meetupsOpen && meetupBody}
      </details>
    </section>
  );
}

function MeetupCard({ meetup, classroomId, viewerId }: { meetup: Meetup; classroomId: string; viewerId?: string }) {
  const queryClient = useQueryClient();
  const [savedAttendance, setSavedAttendance] = useState<Attendance>();
  const [selectedSlotId, setSelectedSlotId] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);
  const meetupKey = ["class-meetups", classroomId];
  const updateMeetup = (updated: Meetup) => {
    queryClient.setQueryData<{ items: Meetup[] }>(meetupKey, current => current && ({
      items: current.items.map(item => item.id === updated.id ? updated : item),
    }));
  };
  const rsvp = useMutation({
    mutationFn: (attendance: Attendance) => api<Meetup>(`/api/v1/class-meetups/${encodeURIComponent(meetup.id)}/rsvp`, {
      method: "PUT",
      body: JSON.stringify({ attendance }),
    }),
    onSuccess: (updated, attendance) => {
      setSavedAttendance(attendance);
      updateMeetup(updated);
    },
  });
  const fix = useMutation({
    mutationFn: (slotId: string) => api<Meetup>(`/api/v1/class-meetups/${encodeURIComponent(meetup.id)}/fix`, {
      method: "POST", body: JSON.stringify({ slot_id: slotId }),
    }),
    onSuccess: updateMeetup,
  });
  const cancel = useMutation({
    mutationFn: () => api<Meetup>(`/api/v1/class-meetups/${encodeURIComponent(meetup.id)}/cancel`, { method: "POST" }),
    onSuccess: updated => { updateMeetup(updated); setConfirmCancel(false); },
  });
  const isOrganizer = !!viewerId && meetup.organizer_id === viewerId;
  const slots = meetup.status === "fixed"
    ? meetup.slots.filter((slot) => slot.id === meetup.fixed_slot_id)
    : meetup.slots;
  /* 12/24 #740: 시간이 지난 모임에는 참석 단추를 보이지 않는다. 정한 시간이 지났으면 끝난 모임, 정하지 못한 채 후보만 다 지났으면 열린 적이 없는 모임이다 */
  const past = slots.length > 0 && slots.every((slot) => new Date(slot.end_at).getTime() <= Date.now());

  return (
    <li className="rounded-md border border-line p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="break-words font-bold">{meetup.title}</h3>
        {!(past && meetup.status === "open") && <span className="rounded-full bg-fill px-2 py-0.5 text-caption text-ink2">{MEETUP_STATUS[meetup.status]}</span>}
      </div>
      {meetup.place && <p className="mt-1 text-ink2">{meetup.place}</p>}
      {meetup.notice && <p className="mt-2 text-ink2">{meetup.notice}</p>}
      {meetup.status !== "cancelled" && slots.length > 0 && <ul className="mt-2 space-y-1 text-ink2">
        {slots.map((slot) => <li key={slot.id}>
          <time dateTime={slot.start_at}>{slotDate.format(new Date(slot.start_at))}</time>
          {" ~ "}<time dateTime={slot.end_at}>{slotTime.format(new Date(slot.end_at))}</time>
        </li>)}
      </ul>}
      {meetup.status !== "cancelled" && <div className="mt-3 grid gap-2 border-t border-line pt-3">
        <p className="text-ink2">참석 {meetup.attendance_count}명</p>
        {meetup.attendees.length > 0 && <p className="text-ink2">참석: {meetup.attendees.join(", ")}</p>}
        {past ? <p className="text-ink2">{meetup.status === "fixed" ? "끝난 모임이에요." : "후보 시간이 모두 지났어요."}</p> : <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" disabled={rsvp.isPending || savedAttendance === "yes"} onClick={() => rsvp.mutate("yes")}>참석할게요</Button>
          <Button type="button" size="sm" variant="gray" disabled={rsvp.isPending || savedAttendance === "no"} onClick={() => rsvp.mutate("no")}>이번엔 어려워요</Button>
        </div>}
        {savedAttendance && <p role="status" className="text-ink2">{savedAttendance === "yes" ? "참석으로 답했어요." : "불참으로 답했어요."}</p>}
        {rsvp.isError && <p role="alert" className="text-danger">응답을 저장하지 못했어요. 다시 시도해 주세요.</p>}
      </div>}
      {isOrganizer && meetup.status !== "cancelled" && <div className="mt-3 grid gap-2 border-t border-line pt-3">
        {meetup.status === "open" && meetup.slots.length > 0 && <>
          <p className="font-semibold">모임 시간 확정</p>
          <fieldset className="grid gap-2">
            <legend className="sr-only">확정할 시간</legend>
            {meetup.slots.map(slot => <label key={slot.id} className="flex items-center gap-2 text-ink2">
              <input type="radio" name={`meetup-slot-${meetup.id}`} value={slot.id} checked={selectedSlotId === slot.id} onChange={() => setSelectedSlotId(slot.id)} />
              {slotDate.format(new Date(slot.start_at))} ~ {slotTime.format(new Date(slot.end_at))}
            </label>)}
          </fieldset>
          <Button type="button" size="sm" disabled={!selectedSlotId} loading={fix.isPending} onClick={() => fix.mutate(selectedSlotId)}>이 시간으로 확정</Button>
          {fix.isError && <p role="alert" className="text-danger">시간을 확정하지 못했어요. 다시 시도해 주세요.</p>}
        </>}
        {!confirmCancel ? <Button type="button" size="sm" variant="plain" onClick={() => setConfirmCancel(true)}>모임 취소</Button> : <div className="grid gap-2 rounded-md bg-fill p-3">
          <p>이 모임을 취소할까요?</p>
          <div className="flex gap-2">
            <Button type="button" size="sm" variant="danger" loading={cancel.isPending} onClick={() => cancel.mutate()}>취소하기</Button>
            <Button type="button" size="sm" variant="gray" disabled={cancel.isPending} onClick={() => setConfirmCancel(false)}>돌아가기</Button>
          </div>
          {cancel.isError && <p role="alert" className="text-danger">모임을 취소하지 못했어요. 다시 시도해 주세요.</p>}
        </div>}
      </div>}
    </li>
  );
}
