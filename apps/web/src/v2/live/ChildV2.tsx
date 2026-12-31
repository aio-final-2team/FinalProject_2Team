import { useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useClassPhotos } from "@/api/classPhotos";
import { SAID_LABEL, careSaid, careSaidShort, useCareRequests, type CareItem } from "@/api/care";
import { needsBusCheck, busCheckShort, pickupCheckShort } from "@/domain/wording";
import { pickupCheckSummary } from "@/features/care/pickupCheck";
import { usePhotoUrl } from "@/api/feed";
import { Back, Chev } from "./Icons";
import { CARE_TYPE, CareSheet, careWasLine, careWhat, careWhen, useCareAct } from "./CareV2";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";
import { Face, thisWeek, useClassId, useKids, type CareNote } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import RecordSheet from "./RecordSheet";
import { PAST_WINDOW_DAYS, groupPastRecords, prevDay, type PastRecordsPage } from "./pastRecords";
import { hm, mdText } from "./when";
import { LoadFailLine, Fail } from "./OnState";

/**
 * 아이 한 명(v2) · 캔버스 V2T02Child. 홈 '아이들'에서 ?id=로 들어온다.
 * 12/21 성주: 등원 시각·보호자는 서버에 데이터가 없어 뺀다. 처리·기록은 이 화면 안 시트로(페이지 이동 줄이기).
 * API: care-requests(+care-decisions), classrooms/{id}/records?date(+POST), 오늘 반 사진 children 묶음, daily-notes?date.
 */
type Rec = { id: string; child_id: string; body: string; note_date?: string; created_at: string };
type Ph = { id: string; file_url: string; faces?: ViewFace[] };

function Thumb({ p, onClick }: { p: Ph; onClick: () => void }) {
  const u = usePhotoUrl(p.file_url);
  return (
    <button type="button" onClick={onClick} aria-label="사진 크게 보기" style={{ display: "block" }}>
      {u.data ? <img src={u.data} alt="" style={{ width: "100%", aspectRatio: "1", objectFit: "contain", background: "var(--tint)", borderRadius: 10, display: "block" }} /> : <span style={{ display: "block", aspectRatio: "1", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
    </button>
  );
}

/** 보호자가 확인한 돌봄 메모(#740 F8). 읽기만 한다. 보호자가 쓴 말 그대로 보이고, 없으면 카드도 없다 */
function CareNotes({ notes }: { notes: CareNote[] }) {
  const [all, setAll] = useState(false);
  if (!notes.length) return null;
  const more = notes.length - 3;
  return (
    <section className="card">
      <div><div className="sh"><h2>돌봄 메모 {notes.length}</h2></div><p className="cap" style={{ marginTop: 2 }}>보호자가 확인한 내용이에요</p></div>
      <div className="list">
        {(all ? notes : notes.slice(0, 3)).map((n) => (
          <div key={n.id} className="li" style={{ flexDirection: "column", alignItems: "flex-start", gap: 2 }}>
            {n.category && <p className="cap" style={{ color: "var(--blue-ink)", fontWeight: 700 }}>{n.category}</p>}
            <p style={{ fontSize: 15, lineHeight: 1.5, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{n.content}</p>
            {n.confirmed_at && <p className="cap num">{mdText(n.confirmed_at)} 확인</p>}
          </div>
        ))}
      </div>
      {more > 0 && <button type="button" className="btn gray sm" style={{ alignSelf: "flex-start" }} aria-expanded={all} onClick={() => setAll(!all)}>{all ? "접기" : `${more}개 더 보기`}</button>}
    </section>
  );
}

/** 지난 관찰 기록. 눌러서 펼치고, 수정·삭제 없이 보기만 한다(오늘 기록과 섞이지 않게 분리) */
function PastRecords({ cls, childId, today }: { cls: string; childId: string; today: string }) {
  const [open, setOpen] = useState(false);
  const yesterday = prevDay(today);
  const past = useInfiniteQuery({
    queryKey: ["v2-child-past-records", cls, childId, yesterday],
    enabled: open && !!cls && !!childId,
    initialPageParam: yesterday,
    queryFn: async ({ pageParam }) => {
      const fetchWindow = (endDate: string) =>
        api<PastRecordsPage>(`/api/v1/classrooms/${cls}/records?date=${endDate}&days=${PAST_WINDOW_DAYS}&child_id=${childId}`);
      const first = await fetchWindow(pageParam);
      if (first.items.length === 0 && first.previous_date) {
        return fetchWindow(first.previous_date);
      }
      return first;
    },
    getNextPageParam: (last) => last.previous_date ?? undefined,
  });
  const groups = groupPastRecords(past.data?.pages.flatMap((p) => p.items) ?? [], today);

  return (
    <div style={{ borderTop: "1px solid var(--sep)", paddingTop: 10, display: "flex", flexDirection: "column", gap: 8 }}>
      <button type="button" className="btn gray sm" style={{ alignSelf: "flex-start" }} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? "지난 기록 접기" : "지난 기록 보기"}
      </button>
      {open && (
        <>
          <p className="cap">지난 기록은 보기만 할 수 있어요. 새 기록은 오늘로 저장돼요.</p>
          {past.isPending && <p className="cap">지난 기록을 불러오는 중이에요</p>}
          {past.isError && !groups.length && !past.isFetching && (
            <LoadFailLine text="지난 기록을 불러오지 못했어요" onRetry={() => void past.refetch()} />
          )}
          {past.isError && !groups.length && past.isFetching && <p className="cap">지난 기록을 불러오는 중이에요</p>}
          {!past.isPending && !past.isError && !groups.length && !past.hasNextPage && <p className="cap">지난 기록이 아직 없어요</p>}
          {groups.map((g) => (
            <div key={g.date} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <p className="cap num" style={{ color: "var(--blue-ink)", fontWeight: 700, paddingTop: 4 }}>{g.label}</p>
              <div className="list">
                {g.items.map((r) => (
                  <div key={r.id} className="li" style={{ flexDirection: "column", alignItems: "flex-start", gap: 2 }}>
                    <p style={{ fontSize: 15, lineHeight: 1.5, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{r.body}</p>
                    <p className="cap num">{hm(r.created_at)}</p>
                  </div>
                ))}
              </div>
            </div>
          ))}
          {past.hasNextPage && (
            <button type="button" className="btn gray sm" style={{ alignSelf: "flex-start" }} disabled={past.isFetchingNextPage} onClick={() => void past.fetchNextPage()}>
              {past.isFetchingNextPage ? "불러오는 중이에요" : "이전 기록 더 보기"}
            </button>
          )}
          {past.isFetchNextPageError && <Fail>이전 기록을 더 불러오지 못했어요. 다시 눌러 주세요.</Fail>}
          {groups.length > 1 && (
            <button type="button" className="btn gray sm" style={{ alignSelf: "flex-start" }} onClick={() => setOpen(false)}>접기</button>
          )}
        </>
      )}
    </div>
  );
}

export default function ChildV2() {
  const [q] = useSearchParams();
  const id = q.get("id") ?? "";
  const cls = useClassId();
  const { today } = thisWeek();
  const kids = useKids();
  const care = useCareRequests(cls);
  const { act, busy, fail, clear } = useCareAct();
  const { day } = useClassPhotos(cls, today);
  const notes = useTodayNotes();
  const recs = useQuery({ queryKey: ["v2-day-records", cls, today], queryFn: () => api<{ items: Rec[] }>(`/api/v1/classrooms/${cls}/records?date=${today}`).then((r) => r.items) });
  const [sheet, setSheet] = useState<CareItem | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const [writing, setWriting] = useState(false);
  const [view, setView] = useState<number | null>(null);
  const qc = useQueryClient();
  /* 잘못 남긴 기록 지우기(DELETE /records/{id}). 두 번 눌러야 지워진다 */
  const [askDel, setAskDel] = useState<string | null>(null);
  const del = useMutation({
    mutationFn: (rid: string) => api<void>(`/api/v1/records/${rid}`, { method: "DELETE" }),
    onSuccess: () => setAskDel(null),
    onSettled: () => qc.invalidateQueries({ queryKey: ["v2-day-records"] }),
  });

  if (!id) return <Navigate to="/teacher/home" replace />;
  const kid = kids.data?.find((k) => k.id === id);
  const name = (cid: string) => kids.data?.find((k) => k.id === cid)?.display_name ?? "";
  const open = (care.data ?? []).filter((c) => c.child_id === id && !done[c.id] && (c.status === "received" || c.status === "assigned"));
  const mine = (recs.data ?? []).filter((r) => r.child_id === id && (!r.note_date || r.note_date === today)).sort((a, b) => a.created_at.localeCompare(b.created_at));
  const photoIds = day.data?.children.find((g) => g.child_id === id)?.photo_ids ?? [];
  const photos = (day.data?.items ?? []).filter((p) => photoIds.includes(p.id)) as Ph[];
  const note = notes.data?.find((n) => n.child_id === id);
  const noteLine = !note ? "오늘 알림장을 아직 만들지 않았어요" : note.sent_at ? "오늘 알림장을 보냈어요" : note.status === "needs_check" || note.open_checks.length ? "오늘 알림장에 확인할 것이 있어요" : "오늘 알림장이 준비됐어요";
  const noteTo = note?.sent_at ? `/teacher/notes/history/${id}?date=${today}` : note && (note.status === "needs_check" || note.open_checks.length) ? "/teacher/notes/check" : "/teacher/notes";
  const nm = kid?.display_name ?? "";

  return (
    <>
      <header className="hd">
        <div className="f1"><Link to="/teacher/home" className="back"><Back />홈</Link></div>
      </header>
      <main className="main">
        <div className="row" style={{ gap: 14 }}>
          {kid && <Face name={nm} photo={kid.profile_photo} size={64} />}
          <h1 className="dp" style={{ fontSize: 28, lineHeight: "36px" }}>{nm}</h1>
        </div>

        {open.map((c) => {
          const unreg = needsBusCheck(c) ? `${busCheckShort(c)} · 확인 필요` : pickupCheckSummary(c, pickupCheckShort(c));
          return (
            <section key={c.id} className="card" style={{ background: "var(--blue-fill)", color: "#fff", gap: 10 }}>
              <p style={{ fontWeight: 700, fontSize: 14 }}>{careSaid(c) ? `${CARE_TYPE[c.type]} · ${SAID_LABEL}` : `${careWhen(c)} ${CARE_TYPE[c.type]}`}</p>
              <p className="dp" style={{ fontSize: 20, lineHeight: "28px", wordBreak: "keep-all", overflowWrap: "anywhere" }}>{careSaid(c) ? careSaidShort(careSaid(c)!.body) : careWhat(c)}</p>
              {careSaid(c) && <p className="num" style={{ fontSize: 14 }}>{careWasLine(c)}</p>}
              {unreg && <p style={{ fontSize: 13, fontWeight: 700, opacity: 0.95 }}>{unreg}</p>}
              <button type="button" className="btn" style={{ background: "#fff", color: "var(--on-white)", height: 48 }} onClick={() => setSheet(c)}>{c.next_action === "confirm" ? "내용 확인하기" : c.type === "medication" ? "투약 완료 기록" : "인계 기록"}</button>
            </section>
          );
        })}

        <CareNotes key={id} notes={kid?.care_notes ?? []} />

        <section className="card">
          <div className="sh"><h2>오늘 기록 {mine.length}</h2><button type="button" className="btn gray sm" onClick={() => setWriting(true)}>+ 기록</button></div>
          {mine.length ? (
            <div className="list">
              {mine.map((r) => (
                <div key={r.id} className="li" style={{ flexDirection: "column", alignItems: "flex-start", gap: 2 }}>
                  <p style={{ fontSize: 15, lineHeight: 1.5, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{r.body}</p>
                  <div className="row" style={{ gap: 10, alignItems: "center" }}>
                    <p className="cap num">{hm(r.created_at)}</p>
                    {askDel === r.id ? (
                      <>
                        <button type="button" className="cap" style={{ color: "var(--danger)", fontWeight: 700 }} disabled={del.isPending} onClick={() => del.mutate(r.id)}>{del.isPending ? "지우는 중" : "지우기 확인"}</button>
                        <button type="button" className="cap" onClick={() => setAskDel(null)}>취소</button>
                      </>
                    ) : (
                      <button type="button" className="cap" aria-label={`${hm(r.created_at)} 기록 지우기`} onClick={() => { del.reset(); setAskDel(r.id); }}>지우기</button>
                    )}
                  </div>
                  {askDel === r.id && <p className="cap">이미 만든 알림장 초안은 그대로예요. 초안을 다시 만들면 빠져요.</p>}
                  {askDel === r.id && del.isError && <Fail>지우지 못했어요. 다시 눌러 주세요.</Fail>}
                </div>
              ))}
            </div>
          ) : <p className="cap">오늘 기록이 없어요</p>}
          {kid && <PastRecords key={id} cls={cls} childId={id} today={today} />}
        </section>

        <section className="card">
          <div className="sh"><h2>{nm}{/[가-힣]$/.test(nm) && (nm.charCodeAt(nm.length - 1) - 0xac00) % 28 ? "이가" : "가"} 나온 사진 {photos.length}</h2></div>
          {photos.length ? (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4,1fr)", gap: 4 }}>{photos.map((p, i) => <Thumb key={p.id} p={p} onClick={() => setView(i)} />)}</div>
          ) : <p className="cap">사진이 아직 없어요</p>}
        </section>

        <Link to={noteTo} className="card" style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
          <p className="f1" style={{ fontSize: 15 }}>{noteLine}</p><span className="chev"><Chev /></span>
        </Link>
      </main>

      {sheet && <CareSheet c={sheet} busy={busy} fail={fail} onClose={() => { clear(); setSheet(null); }} onAct={(d, why, check, extra) => act(sheet, d, why, { pickup_check: check, bus_check: extra?.bus_check, actual_time: extra?.actual_time, actual_date: extra?.actual_date, result_line: extra?.result_line, stale: () => setSheet(null), done: () => { if (d !== "confirm") setDone((v) => ({ ...v, [sheet.id]: d })); setSheet(null); } })} />}
      {writing && <RecordSheet preset={[id]} onClose={() => setWriting(false)} />}
      {view !== null && <PhotoViewer photos={photos} start={view} onClose={() => setView(null)} name={name} returnTo={`child:${id}`} />}
    </>
  );
}
