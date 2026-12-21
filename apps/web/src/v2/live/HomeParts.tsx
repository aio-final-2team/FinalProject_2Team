import { useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useCareRequests, type CareItem } from "@/api/care";
import { useSession } from "@/app/session";
import { Chev } from "./Icons";
import { Face, dayLong, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";

/**
 * 우리 반 홈의 데이터 부분(12/18 설계 1번).
 * - 머리말: 반 이름(세션 classrooms) · 오늘 날짜. 출석은 팀 API에 없어서 쓰지 않는다.
 * - 오늘 케어: GET /care-requests 중 남은 일, 시간 순 3개.
 * - 아이들: GET /classrooms/{id}/children. 챙길 일(투약·하원·상담)이 있는 아이가 앞, 두 줄(10명)까지, 'N명 ›'으로 전체.
 */
const TYPE = { medication: "투약", pickup: "하원" } as const;
const timeOf = (c: CareItem) => (c.type === "medication" ? c.medication_time : c.pickup_time) ?? null;
const openCare = (items?: CareItem[]) =>
  (items ?? []).filter((c) => c.status === "received" || c.status === "assigned").sort((a, b) => (timeOf(a) ?? "99").localeCompare(timeOf(b) ?? "99"));

export function HomeHeader({ actions }: { actions: React.ReactNode }) {
  const user = useSession().user;
  const name = user?.classrooms?.[0]?.name ?? "우리 반";
  return (
    <header className="hd">
      <div className="f1"><h1>{name}</h1><p className="sub num">{dayLong(thisWeek().today)}</p></div>
      <div className="acts">{actions}</div>
    </header>
  );
}

export function HomeCare() {
  const q = useCareRequests(useClassId());
  const open = openCare(q.data);
  return (
    <section className="card">
      <div className="sh"><h2>오늘 케어</h2><Link to="/teacher/care" className="lk">{open.length ? `전체 ${open.length}` : "보기"}<Chev /></Link></div>
      {open.length ? (
        <div className="care">
          {open.slice(0, 3).map((c, i) => (
            <div key={c.id} className={i === 0 ? "on" : ""}><b>{timeOf(c) ?? "오늘"}</b><span>{c.child_name} · {TYPE[c.type]}</span></div>
          ))}
        </div>
      ) : (
        <p className="fn">{q.isLoading ? " " : "남은 돌봄 일정이 없어요."}</p>
      )}
    </section>
  );
}

type CardItem = { child_id: string | null; request_type: string | null; is_urgent: boolean };
export function HomeKids() {
  const kids = useKids();
  const care = useCareRequests(useClassId());
  const cards = useQuery({ queryKey: ["v2-home-cards"], queryFn: () => Promise.all(["needs_review", "in_progress"].map((f) => api<{ items: CardItem[] }>(`/api/v1/cards?filter=${f}&size=100`).then((r) => r.items))).then((x) => x.flat()) });
  const notes = useTodayNotes();
  const [all, setAll] = useState(false);
  /* 12/21: 챙길 일이 있는 아이를 앞으로. 한 아이에 여러 일이 있으면 더 급한 것(rank 작은 것) 하나만 표시
     긴급 문의 > 투약 > 그 밖 돌봄(하원 등) > 상담 > 문의·민원 > 알림장 답장 > 알림장 확인 */
  const tag = new Map<string, { st: string; cls: string; rank: number }>();
  const put = (id: string | null | undefined, st: string, cls: string, rank: number) => { if (id && (tag.get(id)?.rank ?? 99) > rank) tag.set(id, { st, cls, rank }); };
  for (const c of cards.data ?? []) if (c.is_urgent) put(c.child_id, "긴급", "know", 0);
  for (const c of openCare(care.data)) put(c.child_id, TYPE[c.type], c.type === "medication" ? "know" : "kplan", c.type === "medication" ? 1 : 2);
  for (const c of cards.data ?? []) put(c.child_id, /consult/.test(c.request_type ?? "") ? "상담" : c.request_type === "complaint" ? "민원" : "문의", "kplan", /consult/.test(c.request_type ?? "") ? 3 : 4);
  for (const n of notes.data ?? []) {
    if ((n.replies as { status?: string }[] | undefined)?.some((r) => !["sent_or_booked", "completed"].includes(r.status ?? ""))) put(n.child_id, "답장", "kplan", 5);
    if (n.status === "needs_check" || n.open_checks.length) put(n.child_id, "알림장", "kplan", 6);
  }
  const list = [...(kids.data ?? [])].sort((a, b) => (tag.get(a.id)?.rank ?? 9) - (tag.get(b.id)?.rank ?? 9));
  const shown = all ? list : list.slice(0, 10);
  return (
    <section className="card">
      <div className="sh">
        <h2>아이들</h2>
        {list.length > 10 && <button type="button" className="lk" onClick={() => setAll((v) => !v)}>{all ? "접기" : `${list.length}명`}<Chev /></button>}
      </div>
      {kids.isLoading ? null : list.length === 0 ? (
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, padding: "12px 0", textAlign: "center" }}>
          <img src="/v2/on.svg" alt="" style={{ width: 40, height: 40 }} />
          <p className="hl" style={{ fontSize: 15 }}>아직 반에 등록된 아이가 없어요</p>
          <p className="fn">원장님이 아이를 등록하면 여기에 보여요.</p>
        </div>
      ) : (
        <div className="faces">
          {shown.map((k) => {
            const t = tag.get(k.id);
            return (
              <Link key={k.id} to={`/teacher/child?id=${k.id}`} className={`f ${t?.cls ?? ""}`}>
                <Face name={k.display_name} photo={k.profile_photo} size={46} />
                <span style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{k.display_name}</span>
                <span className="st">{t?.st ?? ""}</span>
              </Link>
            );
          })}
        </div>
      )}
    </section>
  );
}

/** 홈 위 [+]: 관찰 기록과 활동 사진 둘 다 남길 수 있게(프로토타입 1211 홈의 '관찰 남기기 · 사진 올리기') */
export function AddButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="ib44 blue" aria-label="기록 남기기" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg>
      </button>
      {open && createPortal(
        <>
          <div className="scrim" onClick={() => setOpen(false)} />
          <div className="sheet" role="dialog" aria-label="기록 남기기">
            <span className="grab" />
            <p className="hl dp" style={{ fontSize: 20 }}>무엇을 남길까요?</p>
            <div className="card flush"><div className="list">
              <Link to="/teacher/records" className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.38 3.62a1 1 0 0 1 3 3L7.37 18.64a2 2 0 0 1-.86.5l-2.87.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z" /></svg></span><div className="f1"><p className="t">관찰 기록</p><p className="m">아이 이야기를 짧게 남겨요</p></div><span className="chev"><Chev /></span></Link>
              <Link to="/teacher/photos" className="li"><span className="ibx"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect width="18" height="18" x="3" y="3" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21" /></svg></span><div className="f1"><p className="t">활동 사진</p><p className="m">오늘 찍은 사진을 올려요</p></div><span className="chev"><Chev /></span></Link>
            </div></div>
          </div>
        </>,
        document.querySelector(".v2.v2-in > .scr") ?? document.body, /* 머리말 안이 아니라 화면 맨 위에 띄운다 */
      )}
    </>
  );
}
