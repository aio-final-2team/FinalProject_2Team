import { api } from "@/api/client";
/* 학부모 v2 · 묻고 전하기에서 찾은 것. AI는 무엇을·언제 것을 찾을지만 정하고(POST /parent/ask),
   내용은 여기서 기존 API(알림장·앨범·원 일정·보낸 요청·버스)로 꺼내 기록된 그대로 보여 준다. 그래서 권한도 기존 그대로다.
   일부만 있으면 있는 것을 먼저 보이고 없는 날은 없다고 말한다. 아무것도 없으면 onEmpty로 '선생님께 묻기' 카드를 띄운다. */
import { Fragment, useEffect, useRef, type ReactNode } from "react";
import { Link } from "react-router";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useAlbum } from "@/api/feed";
import { onePerFile, useFamilyClassPhotos } from "@/api/classPhotos";
import { allergyLine, NO_MARK, noMark, useMeals, type Dish } from "@/api/meals";
import { useMyRequests, type CareInput, type RequestSummary, type RequestType } from "@/api/requests";
import { calendarQuery, kstDate, kstDay, kstHm, useCalendar } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { itemLabel, noMd, type Child } from "@/domain/notes";
import { md, notesOn, useBus } from "./data";
import { ConsultLine, ReqLine } from "./Todo";

export type What = "photos" | "supplies" | "child_day" | "meal" | "medication" | "pickup" | "calendar" | "notices" | "my_requests" | "consultation" | "bus";
export type Look = { what: What; from: string; to: string; need?: string | null };
export type Remaining = { what: What; need?: string | null; from: string | null; to: string | null; reason: "count" | "period" | "expired" | "future" | "invalid" };
export type CancelKind = "medication" | "pickup" | "consultation" | "any";
export type PlanSend = { type: RequestType; date: string | null; body?: string | null; care?: CareInput | null; meds?: CareInput[]; question?: boolean; dates?: string[]; closed?: string[]; more?: boolean; extends_sent?: boolean; date_unclear?: boolean };
export type Plan = { remaining?: Remaining[]; source: "ai" | "rule"; look: Look[]; send: PlanSend | null; sends?: PlanSend[]; cards_changed?: boolean; risk_level: "normal" | "urgent"; adds_to_sent?: boolean; cancel?: CancelKind };

const NOTE_KEYS: Partial<Record<What, string[]>> = { supplies: ["supplies"], child_day: ["child", "day"], meal: ["meal"], medication: ["medication"], pickup: ["pickup"] };
const WHAT_LABEL: Record<What, string> = { photos: "사진", supplies: "준비물", child_day: "아이 이야기", meal: "식단", medication: "투약", pickup: "하원", calendar: "원 일정", notices: "안내문", my_requests: "보낸 요청", consultation: "상담", bus: "버스" };
export function remainingLine(item: Remaining) {
  const farSupplies =
    item.what === "supplies" &&
    item.reason === "future" &&
    !!item.from &&
    item.from === item.to &&
    item.from > addDay(kstDate(0), 31);
  const why = {
    count: "한 번에 네 가지까지 볼 수 있어요. 따로 물어봐 주세요.",
    period: "한 번에 31일까지 볼 수 있어요. 기간을 나눠 물어봐 주세요.",
    expired: "지난 366일까지만 찾아볼 수 있어요.",
    future: farSupplies
      ? "오늘부터 31일 뒤까지만 찾아볼 수 있어요. 가까워지면 다시 물어봐 주세요."
      : item.what === "supplies" ? "준비물을 들고 갈 날짜를 알려 주세요." : "아직 기록이 없는 날이에요.",
    invalid: "날짜를 다시 알려 주세요.",
  };
  return `${WHAT_LABEL[item.what]}${item.from && item.to ? ` ${span(item.from, item.to)}` : ""} · ${why[item.reason]}`;
}
const SHOWN = 7;
const PHOTOS = 6;
const W = "일월화수목금토";

const addDay = (d: string, n: number) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
export const dayList = (from: string, to: string) => { const out: string[] = []; for (let d = from; d <= to && out.length < 31; d = addDay(d, 1)) out.push(d); return out; };
const weekday = (d: string) => W[new Date(`${d}T00:00:00Z`).getUTCDay()];
/** "12월 24일" · "12월 21일~24일" · "11월 30일~12월 2일" */
export const span = (from: string, to: string) => from === to ? md(from) : `${md(from)}~${from.slice(5, 7) === to.slice(5, 7) ? `${Number(to.slice(8))}일` : md(to)}`;
/** 확인 카드의 날짜: "내일(12/25 금)" */
export const dayName = (d: string) => {
  const rel = ["오늘", "내일", "모레"][[0, 1, 2].find((n) => kstDate(n) === d) ?? -1];
  const [, m, dd] = d.split("-").map(Number);
  return `${rel ?? ""}${rel ? "(" : ""}${m}/${dd} ${weekday(d)}${rel ? ")" : ""}`;
};
/** "12월 30일(수)" */
export const dayFull = (d: string) => `${md(d)}(${weekday(d)})`;
/** 이어진 날은 묶는다: "1월 1일~3일, 1월 9일" */
export const spans = (days: string[]) => days.reduce<[string, string][]>((out, d) => { const last = out[out.length - 1]; if (last && addDay(last[1], 1) === d) last[1] = d; else out.push([d, d]); return out; }, []).map(([a, b]) => span(a, b)).join(", ");
const josa = (w: string) => { const c = w.charCodeAt(w.length - 1) - 0xac00; return c >= 0 && c % 28 !== 0 ? "이" : "가"; };

type Props = { look: Look; child: Child; name: string; restored?: boolean; onAsk?: () => void; onEmpty?: () => void };

export function Found(p: Props) {
  const today = kstDate(0);
  if (p.look.what === "supplies" && p.look.need && p.look.need >= today && p.look.from > today) return <SuppliesFound {...p} />;
  if (p.look.what === "medication" || p.look.what === "pickup") return <CareFound {...p} />;
  if (p.look.what === "meal") return <MealFound {...p} />;
  if (NOTE_KEYS[p.look.what]) return <NoteFound {...p} />;
  if (p.look.what === "photos") return <PhotoFound {...p} />;
  if (p.look.what === "calendar" || p.look.what === "notices") return <CalFound {...p} />;
  if (p.look.what === "bus") return <BusFound {...p} />;
  if (p.look.what === "consultation") return <ConsultFound {...p} />;
  return <ReqFound {...p} />;
}

/** 다 불러온 뒤 하나도 없으면 한 번만 알린다 */
function useEmpty(ready: boolean, count: number, onEmpty?: () => void) {
  const told = useRef(false);
  useEffect(() => { if (ready && count === 0 && onEmpty && !told.current) { told.current = true; onEmpty(); } }, [ready, count, onEmpty]);
}

function Shell({ line, children, onAsk, quiet }: { line: ReactNode; children?: ReactNode; onAsk?: () => void; quiet?: boolean }) {
  return (
    <>
      {line}
      {children}
      {!quiet && onAsk && <button type="button" className="chip" style={{ alignSelf: "flex-start" }} onClick={onAsk}>선생님께 묻기</button>}
    </>
  );
}

/** 알림장이 오지 않은 날. 원이 쉰 날은 빼고, 달력이나 그날 알림장을 못 읽었으면 없다고 하지 않는다 */
export const missingDays = (days: string[], closed: string[] | undefined, notes: ({ child_id: string }[] | undefined)[], child: string) =>
  closed ? days.filter((d, i) => !closed.includes(d) && notes[i] && !notes[i].some((n) => n.child_id === child)) : [];

/** 기간 안 알림장에서 이 아이의 그 항목들 */
function useNoteHits(look: Look, child: Child, name: string, restored?: boolean) {
  const days = dayList(look.from, look.to);
  const qs = useQueries({
    queries: days.map((d) => ({
      ...notesOn(d),
      staleTime: restored ? 0 : 60_000,
      ...(restored ? { refetchOnMount: "always" as const } : {}),
    })),
  });
  /* 원이 쉰 날은 서버 달력이 정한다(주말·공휴일·확인한 휴원). 달력을 못 읽으면 빠진 날을 말하지 않는다 */
  const closed = useQuery({ ...calendarQuery(look.from, look.to), enabled: days.length > 1 }).data?.closed_days;
  const ready = qs.every((q) => !q.isPending);
  const keys = NOTE_KEYS[look.what] ?? [];
  const label = (k: string, it: { key: string; label: string }) => k === "child" ? `${name} 이야기` : k === "day" ? "반 활동" : k === "meal" ? "식단" : k === "pickup" ? "하원" : itemLabel(it);
  const hits = days.flatMap((d, i) => {
    const note = qs[i].data?.find((n) => n.child_id === child.id);
    return (note?.content.items ?? []).filter((it) => keys.includes(it.key) && it.value?.trim()).map((it) => ({ d, it }));
  });
  const failed = qs.some((q) => q.isError);
  const missing = missingDays(days, closed, qs.map((q) => q.data), child.id);
  const links = hits.slice(0, SHOWN).map(({ d, it }, k) => (
    <Link key={k} className="src" to={`/parent/notes/${d}`}><b>{md(d)} 알림장 · {label(it.key, it)}</b>{noMd(it.value)}</Link>
  ));
  return { days, ready, failed, hits, missing, links };
}

function NoteFound({ look, child, name, restored, onAsk, onEmpty }: Props) {
  const { days, ready, failed, hits, missing, links } = useNoteHits(look, child, name, restored);
  const fallback = look.what === "supplies" && !!look.need && look.need >= kstDate(0) && ready && !failed && !hits.length;
  useEmpty(ready && !failed && !fallback, hits.length, onEmpty);
  if (fallback) return <SuppliesFound look={look} child={child} name={name} restored={restored} onAsk={onAsk} onEmpty={onEmpty} />;
  if (!ready) return <>알림장을 찾고 있어요.</>;
  const where = span(look.from, look.to);
  const what = WHAT_LABEL[look.what];
  const line = failed ? "알림장을 다 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요."
    : !hits.length ? `${where} 알림장에는 ${what} 내용이 없어요.`
    : days.length === 1 ? `${where} 알림장에 이렇게 적혀 있어요.`
    : `${where} 알림장에 ${what}${josa(what)} ${new Set(hits.map((h) => h.d)).size}번 있었어요.`;
  return (
    <Shell line={line} onAsk={onAsk} quiet={!hits.length && !failed && !!onEmpty}>
      {links}
      {hits.length > SHOWN && <p className="small" style={{ margin: 0 }}>{hits.length - SHOWN}개 더 있어요. 날짜를 좁혀 물어봐 주세요.</p>}
      {missing.length > 0 && hits.length > 0 && <p className="small" style={{ margin: 0 }}>{missing.map((d) => md(d)).join(", ")} 알림장은 아직 없어요.</p>}
    </Shell>
  );
}

const dishText = (d: Dish) => d.name + (d.numbers.length ? `(${d.numbers.map((n) => d.names[n] ?? `${n}번 원에 확인 중`).join("·")})` : "");

/** 식단은 알림장에 적힌 날은 알림장으로, 아직 알림장이 없는 날(오늘·앞날)은 원이 올린 식단표로 답한다 */
function MealFound({ look, child, name, restored, onAsk, onEmpty }: Props) {
  const { days, ready, failed, hits, links } = useNoteHits(look, child, name, restored);
  const menu = useMeals(look.from, look.to, child.id, restored ? { staleTime: 0, refetchOnMount: "always" } : undefined);
  const plan = menu.data.filter((d) => d.meals.length > 0 && !hits.some((h) => h.d === d.date));
  const broken = failed || menu.isError;
  const count = hits.length + plan.length;
  useEmpty(ready && !menu.isPending && !broken, count, onEmpty);
  if (!ready || menu.isPending) return <>식단을 찾고 있어요.</>;
  const where = span(look.from, look.to);
  const line = !count ? (broken ? "식단을 다 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요." : `${where} 식단은 알림장과 식단표에 없어요.`)
    : days.length > 1 ? `${where} 식단이에요.` : `${where} ${hits.length ? "알림장" : "식단표"}에 이렇게 적혀 있어요.`;
  const shown = plan.slice(0, SHOWN);
  return (
    <Shell line={line} onAsk={onAsk} quiet={!count && !broken && !!onEmpty}>
      {links}
      {shown.map((d) => (
        <Link key={d.date} className="src" to={`/parent/all/meals?date=${d.date}`}><b>{md(d.date)}({weekday(d.date)}) 식단표</b>
          {/* 끼니 끝에 붙이면 마지막 음식 하나에 대한 말로 읽혀 줄을 따로 둔다 */}
          {d.meals.map((m) => <Fragment key={m.meal}><span>{m.meal} · {m.dishes.map(dishText).join(", ")}</span>{noMark(m) && <span>{m.meal} · {NO_MARK}</span>}{m.allergy?.map((a) => <strong key={a.item + a.answer}>{m.meal} · {allergyLine(a)}</strong>)}</Fragment>)}
          {d.missing.length > 0 && <span>{d.missing.join(", ")} · 원에 확인 중이에요</span>}
        </Link>
      ))}
      {shown.some((d) => d.meals.some((m) => m.dishes.some((x) => x.numbers.length))) && <p className="small" style={{ margin: 0 }}>괄호 안은 식단표에 적힌 알레르기 재료예요.</p>}
      {Math.max(0, hits.length - SHOWN) + plan.length - shown.length > 0 && <p className="small" style={{ margin: 0 }}>{Math.max(0, hits.length - SHOWN) + plan.length - shown.length}개 더 있어요. 날짜를 좁혀 물어봐 주세요.</p>}
      {broken && count > 0 && <p className="small" style={{ margin: 0 }}>다 불러오지 못해 더 있을 수 있어요.</p>}
    </Shell>
  );
}

type Supplies = {
  date: string;
  items: { document_title: string; lines: string[] }[];
  closed?: boolean;
  closed_name?: string | null;
  checking?: boolean;
  next_school_day?: string | null;
};
export const suppliesText = (line: string) => line.replace(/^\s*-\s+/, "").replace(/\*\*|__/g, "");

export function SuppliesFound({ look, child, restored, onAsk, onEmpty }: Props) {
  const day = look.need!;
  const query = useQuery({
    queryKey: ["child-supplies", child.id, day],
    retry: false,
    ...(restored ? { staleTime: 0, refetchOnMount: "always" as const } : {}),
    queryFn: () => api<Supplies>(`/api/v1/children/${child.id}/supplies?date=${day}`, { signal: AbortSignal.timeout(45_000) }),
  });
  const d = query.data;
  const items = d?.items ?? [];
  const answered = items.length > 0 || !!d?.closed || !!d?.checking;
  useEmpty(!query.isPending && !query.isError, answered ? 1 : 0, onEmpty);
  if (query.isPending) return <>통신문과 일정표를 찾고 있어요.</>;
  if (query.isError) return <>지금은 찾지 못했어요. 잠시 뒤 다시 물어봐 주세요.</>;
  const when = `${md(day)}(${weekday(day)})`;
  const why = d?.closed_name && d.closed_name !== "쉬는 날" ? `(${d.closed_name})` : "";
  const nextWhen = d?.next_school_day ? `${md(d.next_school_day)}(${weekday(d.next_school_day)})` : "";
  const line = d?.closed && d.checking
    ? `${when}은 원이 쉬는 날이에요${why}. 다음 등원일은 원에서 일정을 확인 중이에요.`
    : d?.closed && d.next_school_day
      ? items.length
        ? `${when}은 원이 쉬는 날이에요${why}. 다음 등원일인 ${nextWhen} 준비물은 이렇게 안내했어요.`
        : `${when}은 원이 쉬는 날이에요${why}. 다음 등원일은 ${nextWhen}이고, 준비물은 통신문과 일정표에 아직 없어요.`
      : d?.checking
        ? items.length
          ? `${when}이 쉬는 날인지는 원에서 확인 중이에요. 등원하는 날이라면 아래 준비물을 참고해 주세요.`
          : `${when}이 쉬는 날인지는 원에서 확인 중이에요. 확인된 준비물 안내도 아직 없어요.`
        : items.length
          ? `${when} 준비물은 이렇게 안내했어요.`
          : `${when} 준비물은 통신문과 일정표에 아직 없어요.`;
  const quiet = !!d?.closed && !!d.next_school_day && items.length > 0
    ? true
    : !d?.closed && !d?.checking && (!!onEmpty || !!items.length);
  return <Shell line={line} onAsk={onAsk} quiet={quiet}>
    {items.map((item, i) => <div className="src" key={i}><b>{item.document_title}</b>{item.lines.map((line, j) => <span key={j}>{suppliesText(line)}</span>)}</div>)}
    {items.length > 0 && !d?.closed && !d?.checking && day > kstDate(0) && <p className="small" style={{ margin: 0 }}>전날 알림장에서 한 번 더 확인해 주세요.</p>}
  </Shell>;
}

function PhotoFound({ look, child, name, onAsk, onEmpty }: Props) {
  /* 보호자 글의 아이 사진(앨범)과 선생님이 보낸 반 사진을 같이 본다. 반 사진은 이 집이 받을 수 있는 것만 오고, 아이 반 것만 남긴다 */
  const album = useAlbum({ kind: "class", id: child.classroom_id }, child.id);
  const sent = useFamilyClassPhotos();
  const seen = new Set<string>();
  /* 고른 날 안에서만 같은 파일을 하나로 본다. 먼저 하나로 줄이면 다른 날 올린 쪽이 남아 이 날 사진이 사라진다 */
  const photos = onePerFile([
    ...(album.data ?? []).map((ph) => ({ id: ph.id, day: kstDay(ph.created_at), file_url: ph.file_url, same_file_key: ph.same_file_key })),
    ...(sent.data ?? []).filter((ph) => (ph.child_ids ? ph.child_ids.includes(child.id) : ((ph as { classroom_id?: string }).classroom_id ?? child.classroom_id) === child.classroom_id))
      .map((ph) => ({ id: ph.id, day: ph.taken_on, file_url: ph.file_url, same_file_key: ph.same_file_key })),
  ].filter((ph) => ph.day >= look.from && ph.day <= look.to && !seen.has(ph.file_url) && !!seen.add(ph.file_url)))
    .sort((a, b) => b.day.localeCompare(a.day));
  const pending = album.isPending || sent.isPending;
  const failed = album.isError || sent.isError; /* 한 곳만 못 불러와도 '없어요'라고 하지 않는다 */
  useEmpty(!pending && !failed, photos.length, onEmpty);
  if (pending) return <>사진을 찾고 있어요.</>;
  if (failed && !photos.length) return <Shell line="사진을 다 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요." onAsk={onAsk} />;
  const where = span(look.from, look.to);
  if (!photos.length) return <Shell line={`${where}에 올라온 ${name} 사진은 아직 없어요.`} onAsk={onAsk} quiet={!!onEmpty} />;
  return (
    <Shell line={`${where} ${name} 사진이 ${photos.length}장 있어요.`} onAsk={onAsk}>
      <div className="g3">{photos.slice(0, PHOTOS).map((ph) => <AuthPhoto key={ph.id} photo={ph} alt={`${md(ph.day)} 사진`} className="photo sq" />)}</div>
      {failed && <p className="small" style={{ margin: 0 }}>사진을 다 불러오지 못해 더 있을 수 있어요.</p>}
      <Link className="chip" style={{ alignSelf: "flex-start" }} to="/parent/child">사진 모두 보기</Link>
    </Shell>
  );
}

function CalFound({ look, onAsk, onEmpty }: Props) {
  const cal = useCalendar(look.from, look.to);
  const items = cal.data ?? [];
  useEmpty(!cal.isPending && !cal.isError, items.length, onEmpty);
  if (cal.isPending) return <>원 일정을 찾고 있어요.</>;
  if (cal.isError) return <Shell line="원 일정을 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요." onAsk={onAsk} />;
  const where = span(look.from, look.to);
  const notices = look.what === "notices";
  if (!items.length) return <Shell line={`${where} ${notices ? "안내문에 적힌 날짜가" : "원 일정이"} 없어요.`} onAsk={onAsk} quiet={!!onEmpty} />;
  return (
    <Shell line={`${where} ${notices ? "안내문에 이렇게 적혀 있어요." : `원 일정이 ${items.length}개 있어요.`}`} onAsk={onAsk}>
      {items.slice(0, SHOWN).map((it, k) => (
        <Link key={k} className="src" to={`/parent/schedule?date=${it.date}`}><b>{notices ? it.document_title : `${md(it.date)}${it.end_date && it.end_date !== it.date ? `~${md(it.end_date)}` : ""}`}</b>{notices ? `${md(it.date)} ${it.title}` : it.title}</Link>
      ))}
      {items.length > SHOWN && <Link className="chip" style={{ alignSelf: "flex-start" }} to="/parent/schedule">원 일정 모두 보기</Link>}
    </Shell>
  );
}

/** 투약·귀가: 알림장은 오후에 와서, 그날 낸 요청과 상태(확인 전·확인함·완료)를 먼저 보이고 알림장에 적힌 것이 있으면 같이 */
function CareFound({ look, child, name, restored, onAsk, onEmpty }: Props) {
  const notes = useNoteHits(look, child, name, restored);
  const reqs = useMyRequests();
  const day = (r: RequestSummary) => (r as RequestSummary & { care_date?: string | null }).care_date ?? kstDay(r.created_at ?? r.updated_at);
  const rows = (reqs.data?.items ?? []).filter((r) => r.type === look.what && r.care_date !== null && (!r.child_id || r.child_id === child.id) && day(r) >= look.from && day(r) <= look.to);
  const ready = notes.ready && !reqs.isPending;
  const failed = reqs.isError || notes.failed;
  useEmpty(ready && !failed, rows.length + notes.hits.length, onEmpty);
  if (!ready) return <>{WHAT_LABEL[look.what]} 기록을 찾고 있어요.</>;
  const where = span(look.from, look.to);
  const what = WHAT_LABEL[look.what];
  const none = !rows.length && !notes.hits.length;
  const line = failed && none ? `${what} 기록을 다 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요.`
    : none ? `${where} 보낸 ${what} 요청도, 알림장에 적힌 ${what}도 없어요.`
    : rows.length ? `${where} ${what} 요청이 ${rows.length}건 있어요.` : `${where} 알림장에 이렇게 적혀 있어요.`;
  return (
    <Shell line={line} onAsk={onAsk} quiet={none && !failed && !!onEmpty}>
      {rows.length > 0 && <div className="card rlist">{rows.slice(0, SHOWN).map((r) => <ReqLine key={r.id} r={r} />)}</div>}
      {rows.length > 0 && notes.hits.length > 0 && <>알림장에도 적혀 있어요.</>}
      {notes.links}
      {failed && !none && <p className="small" style={{ margin: 0 }}>{what} 기록을 다 불러오지 못해 더 있을 수 있어요.</p>}
    </Shell>
  );
}

/** 보낸 요청은 보낸 때~마지막 변화가 기간에 걸치면 보인다. 상담은 잡힌 시각으로 찾고, 아직 안 잡힌 상담은 지난 때만 물은 것이 아니면 늘 보인다 */
const DONE = ["completed", "rejected"];
const inRange = (r: RequestSummary, look: Look) => {
  const start = r.consult_start ? kstDay(r.consult_start) : null;
  if (look.what === "consultation" && start) return start >= look.from && start <= look.to;
  if (look.what === "consultation" && !DONE.includes(r.status) && look.to >= kstDate(0)) return true;
  return kstDay(r.created_at ?? r.updated_at) <= look.to && kstDay(r.updated_at) >= look.from;
};

const dayTime = (iso: string) => `${md(kstDay(iso))}(${weekday(kstDay(iso))}) ${kstHm(iso)}`;

/** 상담: 다가올 것 → 진행 중 → 지난 것. 지난 때를 물었는데 그때 것이 없으면 다른 때 한 상담을 알려 준다(기간을 바꿔 가며 다시 묻지 않게) */
function ConsultFound({ look, child, onAsk, onEmpty }: Props) {
  const reqs = useMyRequests();
  const all = (reqs.data?.items ?? []).filter((r) => r.type === "consultation" && (!r.child_id || r.child_id === child.id));
  const start = (r: RequestSummary) => r.consult_start ?? "";
  /* 목록에는 끝 시각이 없다. 지금 하고 있는 상담을 지난 것이라고 하지 않게 시작하고 한 시간까지는 다가올 것과 같이 둔다 */
  const isPast = (r: RequestSummary) => r.status === "completed" || (!!r.consult_start && Date.parse(r.consult_start) + 3_600_000 <= Date.now());
  const pasts = (rs: RequestSummary[]) => rs.filter((r) => r.status !== "rejected" && isPast(r)).sort((a, b) => start(b).localeCompare(start(a)));
  const hits = all.filter((r) => inRange(r, look));
  const live = hits.filter((r) => !DONE.includes(r.status) && !isPast(r)).sort((a, b) => (start(a) || "9").localeCompare(start(b) || "9"));
  const off = hits.filter((r) => r.status === "rejected");
  const other = look.to < kstDate(0) && !pasts(hits).length && !live.length && !off.length ? pasts(all) : [];
  const past = other.length ? other : pasts(hits);
  const n = live.length + past.length + off.length;
  useEmpty(!reqs.isPending && !reqs.isError, n, onEmpty);
  if (reqs.isPending) return <>보낸 요청을 찾고 있어요.</>;
  if (reqs.isError) return <Shell line="보낸 요청을 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요." onAsk={onAsk} />;
  const today = kstDate(0), where = span(look.from, look.to);
  if (!n) return <Shell line={look.to < today ? `${where}에 한 상담은 없어요.` : look.from >= today ? `${where} 잡힌 상담도, 진행 중인 상담 요청도 없어요.`
    : `${addDay(look.from, 31) < look.to ? "지난" : `${where} 한`} 상담도, 잡힌 상담도 없어요.`} onAsk={onAsk} quiet={!!onEmpty} />;
  const last = past[0]?.consult_start;
  const pastLine = !past.length ? "" : past.length === 1 ? (last ? `지난 상담은 ${dayTime(last)}에 있었어요.` : "지난 상담이 1건 있어요.") : `지난 상담은 ${past.length}건${last ? `이고, 가장 최근은 ${dayTime(last)}이에요` : "이에요"}.`;
  const liveLine = !live.length ? "" : live[0].consult_start ? `상담은 ${dayTime(live[0].consult_start)}에 잡혀 있어요.` : `진행 중인 상담 요청이 ${live.length}건 있어요.`;
  const list = (rs: RequestSummary[]) => rs.length > 0 && <div className="card rlist">{rs.slice(0, SHOWN).map((r) => <ConsultLine key={r.id} r={r} start={r.consult_start ?? null} over={r.status === "sent_or_booked" && isPast(r)} showWhen />)}</div>;
  return (
    <Shell line={liveLine || `${other.length ? `${where}에 한 상담은 없어요. ` : ""}${pastLine || `취소했거나 진행하지 않은 상담이 ${off.length}건 있어요.`}`} onAsk={onAsk}>
      {list(live)}
      {live.length > 0 && pastLine && <>{pastLine}</>}
      {list([...past, ...off])}
      {past.length > 0 && <p className="small" style={{ margin: 0 }}>상담에서 나눈 이야기는 여기에서 볼 수 없어요. 궁금한 것은 선생님께 여쭤봐 주세요.</p>}
    </Shell>
  );
}

function ReqFound({ look, child, onAsk, onEmpty }: Props) {
  const reqs = useMyRequests();
  const rows = (reqs.data?.items ?? []).filter((r) => (!r.child_id || r.child_id === child.id) && inRange(r, look));
  useEmpty(!reqs.isPending && !reqs.isError, rows.length, onEmpty);
  if (reqs.isPending) return <>보낸 요청을 찾고 있어요.</>;
  if (reqs.isError) return <Shell line="보낸 요청을 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요." onAsk={onAsk} />;
  const where = span(look.from, look.to);
  if (!rows.length) return <Shell line={`${where} 보낸 요청이 없어요.`} onAsk={onAsk} quiet={!!onEmpty} />;
  return (
    <Shell line={`${where} 보낸 요청이 ${rows.length}건 있어요.`} onAsk={onAsk}>
      <div className="card rlist">{rows.slice(0, SHOWN).map((r) => <ReqLine key={r.id} r={r} />)}</div>
    </Shell>
  );
}

function BusFound({ child, onAsk }: Props) {
  const bus = useBus(child.id);
  return (
    <Shell line={bus.data ? "버스 위치는 여기에서 볼 수 있어요." : "지금 운행 중인 버스 정보가 없어요."} onAsk={onAsk}>
      <Link className="chip" style={{ alignSelf: "flex-start" }} to="/parent/bus">버스 위치 보기</Link>
    </Shell>
  );
}
