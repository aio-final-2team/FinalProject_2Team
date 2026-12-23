import { useState } from "react";
import { FaceEnrollmentCard } from "@/features/face/FaceEnrollment";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useMyRequests, useRequest, type RequestSummary } from "@/api/requests";
import { Buddy, MainLogo } from "@/components/Brand";
import { QueryState } from "@/components/QueryState";
import { Icon } from "@/components/Icon";
import { ChildAvatar, type ProfilePhoto } from "@/components/ChildAvatar";
import { MealRepresentative } from "@/components/MealRepresentative";
import { dateLabel, itemLabel, nameI, noMd, todayKST, type DailyNote } from "@/domain/notes";
import { NoteReply } from "./NoteReply";
import { NotePhotos } from "@/features/notes/NotePhotos";
import { term } from "@/domain/wording";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { kstDate, kstDay, useCalendar } from "@/api/staff";
import type { BusState } from "./ParentFeaturePages";
import { statusTone } from "./parts";

type Me = { user: { display_name: string }; children: { id: string; display_name: string; classroom_id: string; profile_photo?: ProfilePhoto }[] };

/**
 * A-08 학부모 홈 · 오늘 알림장 (디자인 시스템 7.8 블루 머리 · 7.11 알림장 카드).
 * 보호자는 내 아이의 '보낸' 알림장만 받는다 (API 24, open_checks는 늘 빈 목록).
 * 답장·준비물 확인은 문서 3.34(API 62·68). 알림은 아직 API가 없다.
 */
export function ParentHome() {
  const date = todayKST();
  const [selectedChildId, setSelectedChildId] = useState<string | null>(null);
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me") });
  const notes = useQuery({
    queryKey: ["parent-notes", date],
    queryFn: () => api<{ items: DailyNote[] }>(`/api/v1/daily-notes?date=${date}&size=20`).then((r) => r.items),
  });
  const reqs = useMyRequests();
  /* 오늘 하원·투약: 진행 중인 요청(없으면 오늘 끝난 것). 문의·상담·민원은 홈에 올리지 않고 요청 탭에서 본다(12/03) */
  const today = kstDate(0);
  const careOf = (type: "pickup" | "medication"): RequestSummary[] => {
    const all = (reqs.data?.items ?? []).filter((r) => r.type === type);
    const active = all.filter((r) => r.status !== "completed" && r.status !== "rejected");
    return active.length ? active : all.filter((r) => r.status === "completed" && kstDay(r.updated_at) === today);
  };
  /* 다자녀: 오늘 알림장이 온 아이를 먼저 보여 주고, 알림장은 그 아이 것만 쓴다(다른 아이 알림장을 첫째 이름 아래에 띄우지 않는다) */
  const kids = me.data?.children ?? [];
  const child = kids.find((k) => k.id === selectedChildId) ?? kids.find((k) => notes.data?.some((n) => n.child_id === k.id)) ?? kids[0];
  const note = notes.data?.find((n) => n.child_id === child?.id);
  const sentAt = note?.sent_at ? new Date(note.sent_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  const childLine = note?.content.items.find((i) => i.key === "child")?.value;
  const facts = note?.content.items.filter((i) => i.key === "meal" || i.key === "supplies" || i.key === "medication" || i.key === "pickup") ?? [];
  const rest = note?.content.items.filter((i) => i.key === "day") ?? [];
  const story = rest.filter((i, k) => (childLine ? i.value !== childLine : k > 0));

  return (
    <div className="min-h-full pb-8">
      {/* 블루 머리: 학부모 홈에만 브랜드 블루를 넓게 쓴다 */}
      <header className="relative overflow-hidden bg-brand-fill px-4 pb-5 pt-[max(12px,env(safe-area-inset-top))] text-on-brand">
        <div className="mx-auto flex max-w-[680px] items-center justify-between">
          {/* 웹은 옆 메뉴에 로고가 있어 머리에서는 뺀다(12/03 캐릭터 정리) */}
          <MainLogo onBlue className="h-9 lg:invisible" />
          <div className="flex items-center">
            <Link to="/parent/notifications" className="grid size-11 place-items-center rounded-md" aria-label="알림">
              <Icon name="bell" className="size-6" />
            </Link>
          </div>
        </div>
        <div className="relative mx-auto max-w-[680px]">
          <h1 className="mt-3 text-large-title font-bold tracking-[-0.01em]">{child ? `${nameI(child.display_name)}의 오늘` : "오늘"}</h1>
          <p className="mt-0.5 text-footnote font-medium text-on-brand/80">
            {dateLabel(date)}{import.meta.env.VITE_PARENT_PREVIEW === "true" && " · 예시 데이터"}
          </p>
          {kids.length > 1 && <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="아이 선택">{kids.map((kid) => <button key={kid.id} type="button" aria-pressed={child?.id === kid.id} onClick={() => setSelectedChildId(kid.id)} className={`min-h-9 rounded-full px-3 text-footnote font-semibold ${child?.id === kid.id ? "bg-card text-accent-ink" : "bg-white/15 text-on-brand"}`}>{kid.display_name}</button>)}</div>}
        </div>
      </header>

      <div className="mx-auto max-w-[680px] px-4 pt-4">
        {child && <FaceEnrollmentCard key={child.id} childId={child.id} name={child.display_name} />}
        <div className="mb-3 flex items-center justify-between px-1">
          <h2 className="font-display text-headline font-bold">오늘 알림장</h2>
        </div>
        <QueryState queries={[me, notes]} skeleton={3} errorTitle="오늘 알림장을 불러오지 못했어요">
        {!note ? (
          /* 기다리는 표정 버디는 알림장이 오기 전에만 옆에 있다(움직이지 않음, 12/03) */
          <div className="flex items-center gap-3 rounded-2xl bg-card p-4 shadow-card">
            <Buddy face="waiting" className="size-16 shrink-0" />
            <div className="min-w-0">
              <b className="block font-display text-headline">아직 오늘 알림장이 오지 않았어요</b>
              <p className="mt-0.5 text-callout text-ink2">선생님이 보내면 여기에 바로 보여요.</p>
            </div>
          </div>
        ) : (
          <article className="overflow-hidden rounded-[24px] bg-card shadow-card">
            {note.photos?.length ? <div className="px-5 pt-5"><NotePhotos photos={note.photos} /></div> : null}
            <div className="p-5">
              <div className="flex items-start gap-3">
                <ChildAvatar name={child?.display_name ?? "아이"} photo={child?.profile_photo} size={48} tone="tint" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2 text-caption text-ink2">
                    <span className="font-bold text-accent-ink">{child?.display_name ?? "아이"}의 이야기</span>
                    <span className="flex items-center gap-2">
                      {note.corrected_at && <b className="text-lav">정정 {new Date(note.corrected_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })}</b>}
                      <time className="tabular-nums">{sentAt}</time>
                    </span>
                  </div>
                  <h2 className="mt-1.5 text-headline font-bold leading-snug">{noMd(childLine ?? rest[0]?.value ?? "아이의 하루가 도착했어요")}</h2>
                </div>
              </div>
              {story.length > 0 && <div className="mt-4 rounded-xl bg-g p-3.5">
                <p className="mb-1 text-footnote font-semibold text-ink2">오늘의 이야기</p>
                {story.map((i, k) => (
                    <p key={k} className="mt-1 text-callout leading-relaxed">
                      {i.source.type === "request" && <span className="mr-1.5 font-display text-footnote font-semibold text-lav">내 요청</span>}
                      {noMd(i.value)}
                    </p>
                  ))}
              </div>}
              {facts.length > 0 && (
                <><dl className="mt-3 grid gap-2 text-callout sm:grid-cols-2">
                  {facts.map((f, k) => (
                    <div key={k} className="rounded-xl bg-tint px-3.5 py-3">
                      <dt className="font-display text-footnote font-bold text-accent-ink">{itemLabel(f)}</dt>
                      <dd className="mt-0.5 min-w-0 leading-relaxed">{f.source.type === "request" && <span className="mr-1.5 font-display text-footnote font-semibold text-lav">내 요청</span>}{noMd(f.value)}</dd>
                    </div>
                  ))}
                </dl>
                {facts.find((fact) => fact.key === "meal") && <MealRepresentative date={date} />}
                </>
              )}
            </div>
            <NoteReply note={note} />
          </article>
        )}
        </QueryState>

        <section aria-label="오늘 하원·투약" className="mt-5">
          <h2 className="mb-3 px-1 font-display text-headline font-bold">{kids.length > 1 ? "가족의 하원·투약 요청" : "오늘 확인할 일"}</h2>
          <div className="grid grid-cols-2 gap-2">
            <CareTile type="pickup" requests={careOf("pickup")} />
            <CareTile type="medication" requests={careOf("medication")} />
          </div>
        </section>

        {SHOW_OPTIONAL_FEATURES && child && <div className="mt-4"><BusCard childId={child.id} /></div>}

        <section aria-label="소식과 사진" className="mt-5">
          <h2 className="mb-3 px-1 font-display text-headline font-bold">소식과 사진</h2>
          <div className="grid grid-cols-2 gap-2">
            <HomeLink to="/parent/feed?tab=org" icon="inbox" title="원 소식" sub="원에서 전하는 이야기" />
            <HomeLink to="/parent/feed?tab=mine" icon="photo" title="우리 아이 사진" sub="공개된 사진 모아보기" />
          </div>
          <Link to="/parent/feed?tab=class" className="mt-2 flex min-h-12 items-center justify-between rounded-2xl bg-card px-4 text-callout font-semibold shadow-card active:scale-[.99]">
            <span>우리 반 이야기</span><Icon name="chevR" className="size-4 text-ink2" />
          </Link>
        </section>
        <Upcoming from={today} />
      </div>

    </div>
  );
}

function HomeLink({ to, icon, title, sub }: { to: string; icon: string; title: string; sub: string }) {
  return <Link to={to} className="flex min-h-28 flex-col justify-between rounded-2xl bg-card p-4 shadow-card active:scale-[.98]">
    <span aria-hidden className="grid size-9 place-items-center rounded-xl bg-tint text-accent-ink"><Icon name={icon} className="size-5" /></span>
    <span><b className="block font-display text-callout">{title}</b><span className="mt-0.5 block text-footnote text-ink2">{sub}</span></span>
  </Link>;
}

/** 하원 버스 카드: 운행 전에도 자리를 지킨다(12/03 버스 B). 남은 정류장 수만 오므로 점은 '지금 위치 → 우리 정류장'까지만 그린다 */
function BusCard({ childId }: { childId: string }) {
  const bus = useQuery({ queryKey: ["parent-bus", childId], queryFn: () => api<BusState>(`/api/v1/children/${childId}/bus`), refetchInterval: 30_000, retry: false });
  if (bus.isError || !bus.data) return null;
  const b = bus.data;
  const hm = (v: string | null) => (v ? new Date(v).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : null);
  const state = !b.running ? { t: "운행 전", c: "text-ink2" } : b.status === "arrived" ? { t: "도착", c: "text-ok" } : b.status === "stale" ? { t: "위치 확인 중", c: "text-ink2" } : { t: "운행 중", c: "text-lav" };
  const left = b.running ? Math.min(b.remaining_stop_count, 5) : 0;
  return (
    <Link to="/parent/bus" aria-label={`하원 버스 ${state.t}`} className="mb-3 block rounded-2xl bg-card px-4 py-3.5 shadow-card active:scale-[.99]">
      <div className="flex items-center gap-2.5">
        <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-md bg-fill text-ink"><Icon name="bus" className="size-[18px]" /></span>
        <b className="font-display text-callout">하원 버스</b>
        <span className={`ml-auto text-footnote font-bold ${state.c}`}>{state.t}</span>
      </div>
      {/* 운행 전에도 같은 바를 회색으로 둔다. 서버가 운행 전엔 정류장 정보를 주지 않으므로 가운데 점은 운행 중에만 그린다 */}
      <div aria-hidden className="mt-3 flex items-center">
        <span className={`size-2.5 shrink-0 rounded-full ${b.running ? `bg-accent ${b.status === "arrived" ? "" : "shadow-[0_0_0_4px_var(--tint)]"}` : "bg-fill2"}`} />
        {b.running && left > 0
          ? Array.from({ length: left }).flatMap((_, i) => [<span key={`l${i}`} className="h-[3px] flex-1 bg-fill2" />, i < left - 1 ? <span key={`d${i}`} className="size-2 shrink-0 rounded-full bg-fill2" /> : null])
          : <span className={`h-[3px] flex-1 ${b.running ? "bg-accent" : "bg-fill2"}`} />}
        <span className={`size-3 shrink-0 rounded-full border-2 bg-card ${b.running ? "border-accent" : "border-fill2"}`} />
      </div>
      <p className="mt-2 flex justify-between gap-3 text-footnote text-ink2">
        <span>{!b.running ? "운행이 시작되면 위치를 보여 드려요" : b.status === "arrived" ? "우리 정류장에 도착했어요" : b.status === "awaiting_position" ? "버스 위치를 확인하고 있어요" : `우리 정류장까지 ${b.remaining_stop_count}곳`}</span>
        <span className="shrink-0"><b className="text-ink">우리 정류장</b>{b.running && b.status !== "arrived" && hm(b.estimated_arrival_at) ? ` · ${hm(b.estimated_arrival_at)}쯤` : ""}</span>
      </p>
    </Link>
  );
}

/** 오늘 하원·투약: 진행 중인 요청은 모두 보여 주고, 없으면 오늘 끝난 요청을 보여 준다. */
function CareTile({ type, requests }: { type: "pickup" | "medication"; requests: RequestSummary[] }) {
  const label = type === "pickup" ? "하원" : "투약";
  return (
    <section className="min-w-0 rounded-2xl bg-card p-3.5 shadow-card">
      <span className="flex items-center gap-2">
        <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-md bg-fill text-ink"><Icon name={type === "pickup" ? "handover" : "medication"} className="size-4" /></span>
        <b className="font-display text-callout">{label}</b>
      </span>
      {requests.length ? (
        <div className="mt-2 divide-y divide-sep">
          {requests.map((request) => <CareRequestRow key={request.id} type={type} request={request} />)}
        </div>
      ) : <span className="mt-2.5 block text-callout font-semibold text-ink2">오늘 요청 없음</span>}
    </section>
  );
}

function CareRequestRow({ type, request }: { type: "pickup" | "medication"; request: RequestSummary }) {
  const detail = useRequest(request?.id);
  const care = detail.data?.care;
  /* 시간은 보호자가 쓴 그대로 보여 준다("점심 먹고" 같은 글도 있다). 시:분:초로 오면 시:분까지만 */
  const hm = (v?: string | null) => (v ? (/^\d{2}:\d{2}/.test(v) ? v.slice(0, 5) : v) : null);
  const main = type === "pickup" ? care?.pickup_name || care?.pickup_relation : care?.medication_name;
  const sub = [type === "pickup" ? hm(care?.pickup_time) : hm(care?.medication_time), type === "pickup" && care?.pickup_name ? care?.pickup_relation : null].filter(Boolean).join(" · ");
  const label = type === "pickup" ? "하원" : "투약";
  return (
    <Link to={`/parent/requests/${request.id}`} className="block min-w-0 py-2.5 first:pt-1 last:pb-0 active:opacity-70">
      <b className="block truncate text-callout">{main || request.title || `${label} 요청`}</b>
      {sub && <span className="block truncate text-footnote text-ink2">{sub}</span>}
      <span className={`mt-1 block text-footnote font-bold ${statusTone(request.status, request.type)}`}>{term(request.status_label)}</span>
    </Link>
  );
}

/** 다가오는 원 일정 두 개(원 일정 = 가정통신문에서 나온 날짜). 없으면 칸을 숨긴다 */
function Upcoming({ from }: { from: string }) {
  const cal = useCalendar(from, kstDate(30));
  const events = (cal.data ?? []).slice(0, 2);
  if (!events.length) return null;
  return (
    <section aria-label="다가오는 일정" className="mt-4 rounded-2xl bg-card px-4 py-3.5 shadow-card">
      <h2 className="font-display text-callout font-bold">다가오는 일정</h2>
      <ul>
        {events.map((e) => (
          <li key={`${e.date}-${e.title}`} className="flex gap-3 border-t border-sep py-2.5 text-callout first:border-0">
            <b className="w-12 shrink-0 font-display text-accent-ink">{Number(e.date.slice(5, 7))}/{Number(e.date.slice(8, 10))}</b>
            <span className="min-w-0 truncate">{e.title}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
