import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { TYPE_LABEL, useMyRequests, type RequestType } from "@/api/requests";
import { Buddy, MainLogo } from "@/components/Brand";
import { QueryState } from "@/components/QueryState";
import { Icon } from "@/components/Icon";
import { ChildAvatar, type ProfilePhoto } from "@/components/ChildAvatar";
import { MealRepresentative } from "@/components/MealRepresentative";
import { dateLabel, itemLabel, nameI, noMd, todayKST, type DailyNote } from "@/domain/notes";
import { NoteReply } from "./NoteReply";
import { term } from "@/domain/wording";
import { NotePhotos } from "@/features/notes/NotePhotos";

type Me = { user: { display_name: string }; children: { id: string; display_name: string; classroom_id: string; profile_photo?: ProfilePhoto }[] };

/**
 * A-08 학부모 홈 · 오늘 알림장 (디자인 시스템 7.8 블루 머리 · 7.11 알림장 카드).
 * 보호자는 내 아이의 '보낸' 알림장만 받는다 (API 24, open_checks는 늘 빈 목록).
 * 답장·준비물 확인은 문서 3.34(API 62·68). 알림은 아직 API가 없다.
 */
export function ParentHome() {
  const [showSources, setShowSources] = useState(false);
  const date = todayKST();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me") });
  const notes = useQuery({
    queryKey: ["parent-notes", date],
    queryFn: () => api<{ items: DailyNote[] }>(`/api/v1/daily-notes?date=${date}&size=20`).then((r) => r.items),
  });
  const reqs = useMyRequests();
  /* 내가 답해야 멈춘 요청만 홈에 올린다 (상담 시간 고르기, 빠진 내용 채우기) */
  const todo = (reqs.data?.items ?? []).filter((r) => r.status === "needs_info");
  const active = (reqs.data?.items ?? []).filter((r) => !["completed", "rejected", "cancelled"].includes(r.status)).slice(0, 3);
  const child = me.data?.children[0];
  const note = notes.data?.find((n) => n.child_id === child?.id) ?? notes.data?.[0];
  const sentAt = note?.sent_at ? new Date(note.sent_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : "";
  const childLine = note?.content.items.find((i) => i.key === "child")?.value;
  const facts = note?.content.items.filter((i) => i.key === "meal" || i.key === "supplies" || i.key === "medication" || i.key === "pickup") ?? [];
  const rest = note?.content.items.filter((i) => i.key === "day") ?? [];
  const story = rest.filter((i, k) => (childLine ? i.value !== childLine : k > 0));
  const requestTypes: { type: RequestType; label: string; sub: string; icon: string }[] = [
    { type: "inquiry", label: "문의", sub: "궁금한 내용", icon: "inquiry" },
    { type: "consultation", label: "상담", sub: "선생님과 이야기", icon: "consult" },
    { type: "medication", label: "투약", sub: "약 이름·시간", icon: "medication" },
    { type: "pickup", label: "귀가", sub: "데리러 오는 분", icon: "handover" },
    { type: "complaint", label: "민원·건의", sub: "불편하거나 걱정된 일", icon: "complaint" },
  ];

  return (
    <div className="min-h-full pb-8">
      {/* 블루 머리: 학부모 홈에만 브랜드 블루를 넓게 쓴다 */}
      <header className="relative overflow-hidden bg-brand-fill px-4 pb-6 pt-[max(12px,env(safe-area-inset-top))] text-on-brand">
        <div className="mx-auto flex max-w-[680px] items-center justify-between">
          <MainLogo onBlue className="h-9" />
          <div className="flex items-center">
            <Link to="/parent/notifications" className="grid size-11 place-items-center rounded-md" aria-label="알림">
              <Icon name="bell" className="size-6" />
            </Link>
          </div>
        </div>
        <div className="relative mx-auto max-w-[680px] pr-24 lg:pr-32">
          <h1 className="mt-4 text-large-title font-bold tracking-[-0.01em]">{child ? `${nameI(child.display_name)}의 오늘` : "오늘"}</h1>
          <p className="mt-0.5 text-footnote font-medium text-on-brand/80">{dateLabel(date)}</p>
          <p className="mt-2 text-callout font-medium text-on-brand/90">오늘도 아이의 하루를 함께 볼까요?</p>
          <Buddy face="hello" className="m-float absolute -bottom-5 right-0 size-24 lg:-bottom-6 lg:size-28" />
        </div>
      </header>

      <div className="mx-auto max-w-[680px] px-4 pt-4">
        {todo.length > 0 && (
          <section aria-label="함께 확인해요" className="mb-4 overflow-hidden rounded-xl bg-card shadow-card">
            <h2 className="px-4 pt-4 text-callout font-bold text-ink">함께 확인해요 <span className="ml-1 text-footnote text-accent-ink">{todo.length}건</span></h2>
            <ul>
              {todo.slice(0, 3).map((r) => (
                <li key={r.id} className="[&+&]:border-t [&+&]:border-sep">
                  <Link to={`/parent/requests/${r.id}`} className="flex min-h-14 items-center gap-3 px-4 py-3 transition-colors active:bg-fill">
                    <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-tint font-display text-caption font-bold text-accent-ink">{(TYPE_LABEL[r.type] ?? r.type).slice(0, 2)}</span>
                    <span className="min-w-0 flex-1">
                      <b className="block truncate text-headline font-semibold">{r.title ?? "제목 없음"}</b>
                      <span className="text-footnote font-bold text-lav">{term(r.status_label)}</span>
                    </span>
                    <Icon name="chevR" className="size-4 text-ink2" />
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        )}
        <QueryState queries={[me, notes]} skeleton={3} errorTitle="오늘 알림장을 불러오지 못했어요">
        {!note ? (
          <div className="grid justify-items-center gap-2 py-12 text-center">
            <Buddy face="waiting" className="size-20" />
            <b className="text-headline">아직 오늘 알림장이 오지 않았어요</b>
            <p className="text-callout text-ink2">선생님이 보내면 여기에 바로 보여요.</p>
          </div>
        ) : (
          <article className="overflow-hidden rounded-[24px] border-[1.5px] border-accent/25 bg-card shadow-card">
            <div className="p-5">
              <div className="flex items-start gap-3">
                <ChildAvatar name={child?.display_name ?? "아이"} photo={child?.profile_photo} size={48} tone="tint" />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2 text-caption text-ink2">
                    <span className="rounded-full bg-tint px-2.5 py-1 font-bold text-accent-ink">오늘 알림장</span>
                    <span className="flex items-center gap-2">
                      {note.corrected_at && <b className="text-lav">정정 {new Date(note.corrected_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })}</b>}
                      <time className="tabular-nums">{sentAt}</time>
                    </span>
                  </div>
                  <h2 className="mt-1.5 text-headline font-bold leading-snug">{noMd(childLine ?? rest[0]?.value ?? "아이의 하루가 도착했어요")}</h2>
                </div>
              </div>
              <NotePhotos photos={note.photos} />
              {note.photos?.length ? <p className="mt-2 text-caption text-ink2">선생님이 확인한 오늘 사진 {note.photos.filter((photo) => !photo.review_status || photo.review_status === "confirmed").length}장이에요.</p> : null}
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
                    <div key={k} className={`rounded-xl px-3.5 py-3 ${f.key === "supplies" ? "bg-[#FFF5D9]" : f.key === "medication" || f.key === "pickup" ? "bg-lav-tint" : "bg-tint"}`}>
                      <dt className="font-display text-footnote font-bold text-accent-ink">{itemLabel(f)}</dt>
                      <dd className="mt-0.5 min-w-0 leading-relaxed">{f.source.type === "request" && <span className="mr-1.5 font-display text-footnote font-semibold text-lav">내 요청</span>}{noMd(f.value)}</dd>
                    </div>
                  ))}
                </dl>
                {facts.find((fact) => fact.key === "meal") && <MealRepresentative date={date} />}
                </>
              )}
              <button type="button" onClick={() => setShowSources((value) => !value)} aria-expanded={showSources} className="mt-4 flex min-h-11 w-full items-center gap-2 border-t border-sep pt-3 text-left text-footnote font-semibold text-ink2 transition-transform active:scale-[.99]">
                <Icon name="ai" className="size-4 text-accent-ink" />
                이 알림장은 어떻게 만들어졌나요?
                <Icon name="chevR" className={`ml-auto size-4 transition-transform duration-200 ${showSources ? "rotate-90" : ""}`} />
              </button>
              {showSources && (
                <div className="rounded-xl bg-g p-3 text-footnote leading-relaxed text-ink2">
                  <p>AI가 오늘 기록과 원 자료를 모아 초안을 만들었어요.</p>
                  <ul className="mt-1.5 grid gap-1">
                    <li>· 선생님이 적은 오늘 활동과 관찰 기록</li>
                    <li>· 식단표와 원 자료</li>
                    <li>· 이 아이에게 해당하는 투약·귀가 요청</li>
                  </ul>
                  <p className="mt-2 font-semibold text-ink">선생님이 내용을 읽고 확인한 뒤 보낸 알림장이에요.</p>
                </div>
              )}
            </div>
            <NoteReply note={note} />
          </article>
        )}
        </QueryState>

        <section className="mt-6" aria-labelledby="parent-help-title">
          <div className="mb-2.5 flex items-end justify-between px-1">
            <div><h2 id="parent-help-title" className="text-headline font-bold">무엇을 도와드릴까요?</h2><p className="mt-0.5 text-footnote text-ink2">가까운 내용을 고르면 유치온 친구가 함께 정리해요.</p></div>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {requestTypes.map((item, index) => (
              <Link key={item.type} to={`/parent/requests/new?type=${item.type}`} className={`group flex min-h-[84px] items-center gap-3 rounded-2xl bg-card p-3.5 shadow-card transition-transform duration-150 active:scale-[.97] ${index === requestTypes.length - 1 ? "col-span-2" : ""}`}>
                <span className={`grid size-10 shrink-0 place-items-center rounded-xl ${item.type === "complaint" ? "bg-lav-tint text-lav" : "bg-tint text-accent-ink"}`}><Icon name={item.icon} className="size-5" /></span>
                <span className="min-w-0"><b className="block text-callout">{item.label}</b><span className="block truncate text-footnote text-ink2">{item.sub}</span></span>
                <Icon name="chevR" className="ml-auto size-4 shrink-0 text-ink2" />
              </Link>
            ))}
          </div>
        </section>

        {active.length > 0 && (
          <section className="mt-6" aria-labelledby="active-request-title">
            <div className="mb-2.5 flex items-center justify-between px-1"><h2 id="active-request-title" className="text-headline font-bold">진행 중인 내 요청</h2><Link to="/parent/requests" className="text-footnote font-semibold text-accent-ink">전체 보기</Link></div>
            <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
              {active.map((request) => (
                <li key={request.id} className="[&+&]:border-t [&+&]:border-sep"><Link to={`/parent/requests/${request.id}`} className="flex min-h-16 items-center gap-3 px-4 py-3 transition-transform active:scale-[.99]"><span className="grid size-9 shrink-0 place-items-center rounded-xl bg-tint text-caption font-bold text-accent-ink">{(TYPE_LABEL[request.type] ?? request.type).slice(0, 2)}</span><span className="min-w-0 flex-1"><b className="block truncate text-callout">{request.title ?? `${TYPE_LABEL[request.type] ?? "요청"} 내용`}</b><span className="block truncate text-footnote text-ink2">{request.next_action ?? term(request.status_label)}</span></span><span className="shrink-0 rounded-full bg-lav-tint px-2.5 py-1 text-caption font-bold text-lav">{term(request.status_label)}</span></Link></li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-6" aria-labelledby="class-today-title">
          <h2 id="class-today-title" className="mb-2.5 px-1 text-headline font-bold">우리 원과 우리 반</h2>
          <div className="grid gap-2 sm:grid-cols-2">
            <Link to="/parent/calendar" className="flex min-h-16 items-center gap-3 rounded-2xl bg-card px-4 py-3 shadow-card transition-transform active:scale-[.98]"><span className="grid size-10 shrink-0 place-items-center rounded-xl bg-[#FFF5D9] text-[#94671D]"><Icon name="document" className="size-5" /></span><span className="min-w-0 flex-1"><b className="block text-callout">원 일정</b><span className="block truncate text-footnote text-ink2">행사와 준비할 날을 확인해요</span></span><Icon name="chevR" className="size-4 text-ink2" /></Link>
            <Link to="/parent/feed" className="flex min-h-16 items-center gap-3 rounded-2xl bg-card px-4 py-3 shadow-card transition-transform active:scale-[.98]"><span className="grid size-10 shrink-0 place-items-center rounded-xl bg-ok-tint text-ok"><Icon name="photo" className="size-5" /></span><span className="min-w-0 flex-1"><b className="block text-callout">원 소식과 사진</b><span className="block truncate text-footnote text-ink2">오늘 올라온 이야기를 보아요</span></span><Icon name="chevR" className="size-4 text-ink2" /></Link>
          </div>
        </section>

        <section className="mt-6" aria-labelledby="next-feature-title">
          <div className="mb-2.5 px-1"><h2 id="next-feature-title" className="text-headline font-bold">새 기능 화면</h2><p className="mt-0.5 text-footnote text-ink2">API 연결 전에 최종 화면과 동선을 먼저 볼 수 있어요.</p></div>
          <div className="grid grid-cols-2 gap-2">
            {[
              ["/parent/photos", "photo", "선생님 사진", "얼굴 확인·성장 영상"],
              ["/parent/community", "class", "우리 반 이야기", "놓친 소식·반 모임"],
              ["/parent/bus", "hourglass", "통학버스", "남은 정류장·도착 예정"],
              ["/parent/consultations", "consult", "화상 상담", "예약 시간·상담 입장"],
            ].map(([to, icon, title, sub]) => (
              <Link key={to} to={to} className="min-h-[116px] rounded-2xl bg-card p-3.5 shadow-card transition-transform duration-150 active:scale-[.97]">
                <span className="grid size-10 place-items-center rounded-xl bg-tint text-accent-ink"><Icon name={icon} className="size-5" /></span>
                <b className="mt-3 block text-callout">{title}</b>
                <span className="mt-0.5 block text-footnote leading-snug text-ink2">{sub}</span>
              </Link>
            ))}
          </div>
        </section>
      </div>

    </div>
  );
}
