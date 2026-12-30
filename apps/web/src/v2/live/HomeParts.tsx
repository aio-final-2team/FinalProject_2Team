import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { careDay, careToCheck, useCareRequests, type CareItem } from "@/api/care";
import { useSession } from "@/app/session";
import { isNoteReplyDone } from "@/domain/status";
import { careOrder } from "./careClock";
import { Chev } from "./Icons";
import { Face, NoClass, dayLong, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import RecordSheet from "./RecordSheet";
import { LoadFailLine } from "./OnState";

/**
 * 우리 반 홈의 데이터 부분(12/18 설계 1번).
 * - 머리말: 반 이름(세션 classrooms) · 오늘 날짜. 출석은 팀 API에 없어서 쓰지 않는다.
 * - 오늘 케어: GET /care-requests 중 남은 투약·하원 건수만 요약. 시간대별 목록은 상세 화면.
 * - 아이들: GET /classrooms/{id}/children. 챙길 일(투약·하원·상담)이 있는 아이가 앞, 두 줄(10명)까지, 'N명 ›'으로 전체.
 */
const TYPE = { medication: "투약", pickup: "하원" } as const;
const openCare = (items?: CareItem[]) =>
  (items ?? []).filter((c) => (c.status === "received" || c.status === "assigned") && careDay(c) === new Date(Date.now() + 9 * 3600_000).toISOString().slice(0, 10)).sort((a, b) => careOrder(a) - careOrder(b)); /* 12/23 오늘 케어 화면과 같은 순서 */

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
  const cls = useClassId();
  const care = useCareRequests(cls, false, true);
  const open = openCare(care.data);
  const unknown = (care.data ?? []).filter((c) => c.date_unclear && (c.status === "received" || c.status === "assigned")).length;
  if (!cls) return <NoClass />; /* 맡은 반이 없으면 케어·아이들 대신 한 줄로 */

  /* 할 일이 없으면 한 줄로 줄인다(#740). 없다는 말은 꼭 남긴다: 칸이 사라지면 없는 것인지 못 불러온 것인지 알 수 없다 */
  const had = (care.data ?? []).some((c) => careDay(c) === thisWeek().today);
  if (!open.length && !care.isError) return (
      <Link to="/teacher/care" className="card hline"><h2>오늘 케어</h2><p className="fn f1">{care.isPending ? "불러오고 있어요" : unknown ? `날짜 확인 ${unknown}건` : had ? "남은 요청 없음" : "오늘 요청 없음"}</p><span className="chev"><Chev /></span></Link>
  );

  if (care.isError) return <section className="card"><div className="sh"><h2>오늘 케어</h2></div><LoadFailLine text="최신 요청을 불러오지 못했어요" onRetry={() => void care.refetch()} /></section>;
  const medication = open.filter((c) => c.type === "medication").length;
  const pickup = open.length - medication;
  const check = open.filter((c) => careToCheck(c, thisWeek().today)).length;
  return <Link to="/teacher/care" className="card hline"><h2>오늘 케어</h2><p className="fn num f1">투약 {medication}건 · 하원 {pickup}건{unknown > 0 && ` · 날짜 확인 ${unknown}건`}</p>{check > 0 && <span className="acount f" aria-label={`확인할 요청 ${check}건`}><span className="num">{check}</span></span>}<span className="chev"><Chev /></span></Link>;
}

type CardItem = { child_id: string | null; request_type: string | null; is_urgent: boolean };
const homeCards = async (filter: string) => {
  const path = `/api/v1/cards?filter=${filter}&size=100`;
  const first = await api<{ items: CardItem[]; total: number }>(`${path}&page=1`);
  const items = [...first.items];
  for (let page = 2; items.length < first.total; page++) {
    const next = await api<{ items: CardItem[]; total: number }>(`${path}&page=${page}`);
    if (!next.items.length) throw new Error("아이별 할 일을 모두 불러오지 못했어요.");
    items.push(...next.items);
  }
  return items;
};
export function HomeKids() {
  const kids = useKids();
  const care = useCareRequests(useClassId());
  const cards = useQuery({ queryKey: ["v2-home-cards"], queryFn: () => Promise.all(["needs_review", "in_progress"].map(homeCards)).then((x) => x.flat()) });
  const notes = useTodayNotes();
  const [all, setAll] = useState(false);
  /* 12/21: 챙길 일이 있는 아이를 앞으로. 한 아이에 여러 일이 있으면 더 급한 것(rank 작은 것) 하나만 표시
     긴급 문의 > 투약 > 그 밖 돌봄(하원 등) > 상담 > 문의·민원 > 알림장 답장 > 알림장 확인 */
  const tag = new Map<string, { st: string; cls: string; rank: number }>();
  const put = (id: string | null | undefined, st: string, cls: string, rank: number) => { if (id && (tag.get(id)?.rank ?? 99) > rank) tag.set(id, { st, cls, rank }); };
  for (const c of cards.data ?? []) if (c.is_urgent) put(c.child_id, "긴급", "know", 0);
  for (const c of openCare(care.data)) put(c.child_id, TYPE[c.type], c.type === "medication" ? "know" : "kplan", c.type === "medication" ? 1 : 2);
  for (const c of care.data ?? []) if (c.date_unclear && (c.status === "received" || c.status === "assigned")) put(c.child_id, "날짜 확인", "kplan", 2);
  for (const c of cards.data ?? []) put(c.child_id, /consult/.test(c.request_type ?? "") ? "상담" : c.request_type === "complaint" ? "민원" : "문의", "kplan", /consult/.test(c.request_type ?? "") ? 3 : 4);
  for (const n of notes.data ?? []) {
    if ((n.replies as { status?: string }[] | undefined)?.some((r) => !isNoteReplyDone(r.status))) put(n.child_id, "답장", "kplan", 5);
    if (n.status === "needs_check" || n.open_checks.length) put(n.child_id, "알림장", "kplan", 6);
  }
  const list = [...(kids.data ?? [])].sort((a, b) => (tag.get(a.id)?.rank ?? 9) - (tag.get(b.id)?.rank ?? 9));
  const shown = all ? list : list.slice(0, 10);
  if (kids.isError && !kids.data) return <section className="card"><div className="sh"><h2>아이들</h2></div><LoadFailLine text="아이 목록을 불러오지 못했어요" onRetry={() => void kids.refetch()} /></section>;
  if (!shown.length) return kids.isSuccess ? <section className="card"><div className="sh"><h2>아이들</h2></div><p className="fn">원장님이 아이를 등록하면 여기에 보여요.</p></section> : null;

  return (
    <section className="card">
      <div className="sh">
        <h2>아이들</h2>
        {list.length > 10 && <button type="button" className="lk" onClick={() => setAll((v) => !v)}>{all ? "접기" : `${list.length}명`}<Chev /></button>}
      </div>
      <div className="faces">
        {shown.map((k) => {
          const t = tag.get(k.id);
          return (
            <Link key={k.id} to={`/teacher/child?id=${k.id}`} className={`f ${t?.cls ?? ""}`}>
              <Face name={k.display_name} photo={k.profile_photo} size={46} />
              <span style={{ maxWidth: "100%", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{k.display_name}</span>
              {t && <span className="st">{t.st}</span>}
            </Link>
          );
        })}
      </div>
      {(cards.isError || care.isError || notes.isError) && <LoadFailLine text="아이별 할 일 일부를 불러오지 못했어요" onRetry={() => { if (cards.isError) void cards.refetch(); if (care.isError) void care.refetch(); if (notes.isError) void notes.refetch(); }} />}
    </section>
  );
}

/** 홈 위 [+]: 기록 시트를 바로 연다. 관찰 기록·사진 올리기는 시트 안 탭(12/21) */
export function AddButton() {
  const [q, setQ] = useSearchParams();
  const [rec, setRec] = useState(q.get("record") === "1"); /* /teacher/records로 들어오면 홈에서 기록 시트를 바로 연다 */
  /* 주소의 record는 열자마자 지운다. 남겨 두면 뒤로 갔을 때 닫은 시트가 다시 열린다 */
  const asked = q.has("record");
  useEffect(() => { if (asked) setQ({}, { replace: true }); }, [asked, setQ]);
  if (!useClassId()) return null; /* 기록·사진은 반 아이에게 남긴다 */
  return (
    <>
      <button type="button" className="ib44 blue" aria-label="기록 남기기" aria-haspopup="dialog" onClick={() => setRec(true)}>
        <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14" /><path d="M12 5v14" /></svg>
      </button>
      {rec && <RecordSheet onClose={() => setRec(false)} />}
    </>
  );
}
