/** 옛 응답에만 적용하는 읽기 호환. 새 칸의 null/0은 서버의 판단으로 보존한다. */
import { api } from "./client";
import type { CardItem, InboxQueue, InboxSummary } from "./cards";

type Review = { allowed_actions: string[]; target: { card_id: string | null; source_kind: string; source_id: string } };
export type InboxPage = { items: CardItem[]; total: number; page: number; size: number; counts: Record<string, number>; type_counts: Record<string, number>; summary?: InboxSummary | null };
const own = (value: object, key: string) => Object.prototype.hasOwnProperty.call(value, key);
const filters = ["needs_review", "uncertain", "in_progress", "on_hold", "done"] as const;
export const queueFilter = (queue: InboxQueue) => queue === "teacher_waiting" ? "in_progress" : queue === "teacher_done" || queue === "done_today" ? "done" : "needs_review";
export const inboxUrl = (queue: InboxQueue, page: number, size: number) => `/api/v1/cards?filter=${queueFilter(queue)}&queue=${queue}&size=${size}&page=${page}`;

async function all<T>(path: string): Promise<T[]> {
  const first = await api<{items:T[];total:number}>(`${path}page=1&size=100`);
  const rows = [...first.items];
  for (let page=2; rows.length<first.total && page<=100; page++) {
    const next=await api<{items:T[];total:number}>(`${path}page=${page}&size=100`);
    if (!next.items.length) break; // 옛 화면의 부분 읽기도 이미 받은 행을 버리지 않는다.
    rows.push(...next.items);
  }
  return rows;
}

/** 기존 화면의 bucket·리뷰 권한만으로 옛 응답을 투영한다. 새 필드가 있으면 절대 덮지 않는다. */
export function legacyRows(groups: Record<string, CardItem[]>, reviews: Review[]): CardItem[] {
  const rows = [...new Map<string, CardItem>(filters.flatMap(f=>(groups[f]??[]).map(r=>[r.id,{...r, ...(!own(r,"inbox_filter")?{inbox_filter:f}:{})}] as const))).values()];
  const actionable=reviews.filter(r=>r.allowed_actions.length);
  const checked=new Set(reviews.map(r=>r.target.card_id));
  const judged=new Set(actionable.map(r=>r.target.card_id));
  const mixed=new Set<string>();
  for (const review of actionable.filter(r=>r.target.source_kind==="request" && r.allowed_actions.includes("create_followup"))) {
    const candidates=filters.flatMap(f=>(groups[f]??[]).filter(r=>r.request_id===review.target.source_id));
    const card=candidates.find(r=>r.kind!=="director_report")??candidates[0];
    if(card) mixed.add(card.id);
  }
  return rows.map(row=>{
    const bucket=row.inbox_filter;
    const tab=bucket==="done"?"done":bucket==="in_progress"||bucket==="on_hold"?"in_progress":bucket==="needs_review"||bucket==="uncertain"&&row.kind!=="director_report"?"needs_review":null;
    if(!own(row,"teacher_tab")) row.teacher_tab=row.kind==="daily_note"?null:mixed.has(row.id)?"needs_review":tab;
    if(!own(row,"home_tab")) {
      const open=bucket==="needs_review"||bucket==="uncertain";
      const ask=mixed.has(row.id)&&!(row.is_urgent&&bucket==="needs_review") || open&&!row.is_urgent&&row.kind!=="daily_note"&&row.kind!=="director_report"&&(judged.has(row.id)||bucket==="uncertain"&&["inquiry","complaint"].includes(row.request_type??""));
      const send=bucket==="needs_review"&&row.kind==="reply_draft"&&!row.is_urgent&&!checked.has(row.id)&&!mixed.has(row.id);
      row.home_tab=row.teacher_tab===null?null:ask?"ask":send?"send":null;
    }
    return row;
  });
}

function select(rows: CardItem[], queue: InboxQueue): CardItem[] {
  if(queue==="teacher_now") return rows.filter(r=>r.teacher_tab==="needs_review");
  if(queue==="teacher_waiting") return rows.filter(r=>r.teacher_tab==="in_progress");
  if(queue==="teacher_done") return rows.filter(r=>r.teacher_tab==="done");
  if(queue==="teacher_ask"||queue==="teacher_send") return rows.filter(r=>r.home_tab===queue.slice(8));
  if(queue==="reports") return rows.filter(r=>r.kind==="director_report"&&["needs_review","uncertain"].includes(r.inbox_filter??""));
  if(queue==="done_today") return rows.filter(r=>r.inbox_filter==="done"); // 옛 오늘 타일은 전체 끝남을 열었다.
  return rows.filter(r=>r.inbox_filter!=="done"&&r.inbox_filter!=="unassigned"&&(queue!=="delayed"||r.is_delayed));
}

export async function readInbox(queue: InboxQueue, page=1, size=100, requestType?: string): Promise<InboxPage> {
  const primary=await api<InboxPage>(inboxUrl(queue,page,size)+(requestType?`&request_type=${requestType}`:""));
  if(own(primary,"summary")&&primary.items.every(r=>own(r,"teacher_tab")&&own(r,"home_tab"))) return primary;
  const [pages,reviews]=await Promise.all([
    Promise.all(filters.map(f=>all<CardItem>(`/api/v1/cards?filter=${f}&${requestType?`request_type=${requestType}&`:""}`))),
    all<Review>("/api/v1/staff/reviews?").catch(()=>[]),
  ]);
  const rows=legacyRows(Object.fromEntries(filters.map((f,i)=>[f,pages[i]])),reviews);
  const selected=select(rows,queue);
  const count=(q: InboxQueue)=>select(rows,q).length;
  const summary:InboxSummary={waiting:count("waiting"),delayed:count("delayed"),done_today:count("done_today"),reports:count("reports"),unassigned:primary.counts?.unassigned??0,teacher_now:count("teacher_now"),teacher_waiting:count("teacher_waiting"),teacher_done:count("teacher_done")};
  return {...primary,items:selected.slice((page-1)*size,page*size),total:selected.length,page,size,
    counts:primary.counts??{},type_counts:primary.type_counts??{},...(!own(primary,"summary")?{summary}:{})};
}
