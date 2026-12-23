import { useEffect, useRef, useState, type ReactNode } from "react";
import { AGENT } from "@/domain/agentNames";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useClassPhotos, type PhotoDay } from "@/api/classPhotos";
import { ApiError, api } from "@/api/client";
import { useCreatePost, usePhotoUrl } from "@/api/feed";
import { fetchBlobUrl } from "@/api/client";
import { Back, Check } from "./Icons";
import { dayLong, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import { photoDate } from "@/features/notes/photos/photoDate";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";
import RecordSheet from "./RecordSheet";
import { useSheetBack } from "@/components/useSheetBack";

/**
 * 사진(v2, 12/22 이름 바꿈 · 지난 6일 앨범 추가) · 12/21 성주: 올린 사진은 알림장·가정에 보내기·반 피드에 쓰인다. 한 화면에서 헷갈리지 않게, 페이지 이동은 줄인다.
 * 12/22 성주 승인 순서: 1 사진 올리기(기록 시트) → 2 사진 속 아이 확인(FacesV2) → 3 보낼 곳 선택(이 화면)
 *   → 4 보낼 곳에 맞는 사진 고르기 → 5 공개 대상·글 확인 후 올리기(4·5는 같은 시트 안에서 넘김).
 * 위에서부터: 사진 AI가 한 일 + 지금 할 일(버튼 하나) → 단계 1~3 → 오늘 모인 사진 → 지난 6일.
 * API: GET/POST classrooms/{id}/class-photos(PhotoDay), POST .../class-photos/publish {photo_ids ≤20}(사진에 붙은 아이 가정만),
 *      POST classrooms/{id}/posts(글+파일). 서버에 사진 시각·비슷한 사진 묶음이 없어 시간별 묶음은 넣지 않았다.
 */
type P = { id: string; status: string; file_url: string; faces?: ViewFace[] };

/** 지난 6일 앨범(12/22 성주 B안). 날짜를 주는 API가 없어 하루씩 GET class-photos?taken_on=. 사진이 있는 날만 날짜 묶음으로 */
function PastAlbum({ cls, today, onOpen }: { cls: string; today: string; onOpen: (photos: P[], i: number, date: string) => void }) {
  const days = [1, 2, 3, 4, 5, 6].map((n) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10));
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], enabled: !!cls, retry: false, staleTime: 60_000, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  const groups = days.map((d, i) => ({ d, items: (qs[i].data?.items ?? []) as P[] })).filter((g) => g.items.length);
  if (!groups.length) return null;
  return (
    <>
      {groups.map((g) => (
        <div key={g.d} style={{ display: "grid", gap: 8 }}>
          <div className="sh"><h2 style={{ fontSize: 15 }}>{dayLong(g.d)}</h2><span className="cap num">{g.items.length}장</span></div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
            {g.items.map((p, i) => <Thumb key={p.id} p={p} tag={p.status === "failed" ? "정리 못함" : undefined} onClick={() => onOpen(g.items, i, g.d)} />)}
          </div>
        </div>
      ))}
    </>
  );
}
/** num: 반 피드처럼 고른 순서가 중요한 곳에서 체크 대신 번호를 보인다 */
function Thumb({ p, tag, q, on, num, dim, onClick }: { p: P; tag?: string; q?: boolean; on?: boolean; num?: number; dim?: boolean; onClick?: () => void }) {
  const url = usePhotoUrl(p.file_url);
  const body = (
    <>
      {url.data ? <img src={url.data} alt="" style={{ width: "100%", aspectRatio: "1", objectFit: "cover", borderRadius: 10, display: "block", opacity: dim ? 0.35 : 1 }} /> : <span style={{ display: "block", aspectRatio: "1", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
      {tag && <span style={{ position: "absolute", left: 5, bottom: 5, fontSize: 11, fontWeight: 700, padding: "1px 6px", borderRadius: 6, background: q ? "var(--blue-fill)" : "rgba(255,255,255,.92)", color: q ? "#fff" : "#0B1F3A" }}>{tag}</span>}
      {on !== undefined && <span style={{ position: "absolute", top: 5, right: 5, width: 22, height: 22, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "rgba(0,0,0,.25)", border: on ? 0 : "1.5px solid #fff", fontSize: 12, fontWeight: 700 }}>{on && (num ? <span className="num">{num}</span> : <Check />)}</span>}
    </>
  );
  return onClick ? <button type="button" onClick={onClick} style={{ position: "relative", display: "block" }} aria-pressed={on}>{body}</button> : <div style={{ position: "relative" }}>{body}</div>;
}

const chunk = <T,>(a: T[], n: number) => Array.from({ length: Math.ceil(a.length / n) }, (_, i) => a.slice(i * n, i * n + n));
/** 이름 몇 개만 보이고 나머지는 '외 N명' */
const names3 = (a: string[]) => (a.length > 3 ? `${a.slice(0, 3).join(", ")} 외 ${a.length - 3}명` : a.join(", "));

/** 단계 줄: 번호 동그라미(끝남=체크) + 제목 + 상태 한 줄 + 지금 단계일 때만 버튼 */
function Step({ n, title, note, state, children }: { n: number; title: string; note: string; state: "done" | "now" | "wait"; children?: ReactNode }) {
  return (
    <div className="row" style={{ gap: 12, alignItems: "center", padding: "12px 0" }} aria-current={state === "now" ? "step" : undefined}>
      <span className="num" aria-hidden style={{ flex: "none", width: 26, height: 26, borderRadius: "50%", display: "grid", placeItems: "center", fontSize: 13, fontWeight: 700, background: state === "done" ? "var(--mint-tint)" : state === "now" ? "var(--blue-fill)" : "var(--tint)", color: state === "done" ? "var(--ok)" : state === "now" ? "#fff" : "var(--ink3, var(--ink2))" }}>{state === "done" ? <Check /> : n}</span>
      <div className="f1" style={{ minWidth: 0 }}>
        <p style={{ fontSize: 15, fontWeight: 700, color: state === "wait" ? "var(--ink2)" : "var(--ink)" }}><span className="sr-only">{n}단계 </span>{title}</p>
        <p className="cap">{note}</p>
      </div>
      {children}
    </div>
  );
}

export default function PhotosV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const [q] = useSearchParams();
  const date = photoDate(q.get("date"), today);
  const dateLabel = date === today ? "오늘" : dayLong(date);
  const { day, upload, publish } = useClassPhotos(cls, date);
  const kids = useKids();
  const notes = useTodayNotes();
  const post = useCreatePost({ kind: "class", id: cls });
  /* 12/22 올리기는 기록 시트의 사진 고르기(번호 격자)와 같은 흐름 하나로 */
  const [pickOpen, setPickOpen] = useState(false);
  const [back, setBack] = useState<string[]>([]); /* 흐린 사진 중 선생님이 다시 넣은 것 */
  const [sheet, setSheet] = useState<"home" | "feed" | null>(null);
  /* 시트 안 단계: 4 사진 고르기 → 5 확인하고 올리기 */
  const [stage, setStage] = useState<"pick" | "confirm">("pick");
  const [off, setOff] = useState<Record<string, boolean>>({});
  const [pick, setPick] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [done, setDone] = useState("");
  const [sendError, setSendError] = useState("");
  const [view, setView] = useState<number | null>(null);
  const nav = useNavigate();
  const fromFeed = false; /* 12/23 반 피드 올리기를 숨겨서 ?feed=1로 시트를 열지 않는다 */
  const destinationStep = q.get("step") === "destination";
  const destinationRef = useRef<HTMLElement>(null);
  useEffect(() => { void day.refetch(); }, []); // eslint-disable-line react-hooks/exhaustive-deps -- 얼굴 확인에서 돌아오면 새로 받는다
  useEffect(() => { if (destinationStep) destinationRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [destinationStep]);

  const d = day.data;
  const items = (d?.items ?? []) as P[];
  const blurry = (d?.blurry ?? []).filter((id) => !back.includes(id));
  const review = (d?.review ?? []).filter((r) => r.decision === "ambiguous") as { id: string; photo_id: string }[];
  const groups = d?.children ?? [];
  const [past, setPast] = useState<{ photos: P[]; i: number; date: string } | null>(null);
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "";
  const whoIn = (pid: string) => groups.filter((g) => g.photo_ids.includes(pid)).map((g) => name(g.child_id)).filter(Boolean);
  const tagOf = (p: P) => {
    if (p.status === "failed") return { t: "정리 못함" };
    if (blurry.includes(p.id)) return { t: "흐림" };
    if (review.some((r) => r.photo_id === p.id)) return { t: "확인 필요", q: true };
    const w = whoIn(p.id);
    if (!w.length) return p.status === "processing" ? { t: "정리 중" } : undefined;
    return { t: w.length > 1 ? `${w[0]} 외 ${w.length - 1}` : w[0] };
  };
  const usable = items.filter((p) => p.status !== "failed" && !blurry.includes(p.id));
  /* 가정에 보내기 후보: 이름이 붙었고 아직 확인할 얼굴이 없고 안 보낸 사진 */
  const sendable = usable.filter((p) => p.status !== "published" && whoIn(p.id).length > 0 && !review.some((r) => r.photo_id === p.id));
  const processing = items.some((p) => p.status === "processing");
  const currentStep = !items.length ? 1 : processing || review.length ? 2 : 3;
  const failed = items.filter((p) => p.status === "failed");
  const sent = items.filter((p) => p.status === "published").length;
  const homes = new Set(groups.filter((g) => g.photo_ids.some((id) => sendable.some((p) => p.id === id && !off[id]))).map((g) => g.child_id)).size;
  const sendIds = sendable.filter((p) => !off[p.id]).map((p) => p.id);
  const homeNames = groups.filter((g) => g.photo_ids.some((id) => sendIds.includes(id))).map((g) => name(g.child_id)).filter(Boolean);
  const openSheet = (s: "home" | "feed") => { setOff({}); setSendError(""); setStage("pick"); setDone(""); setSheet(s); };
  const closeSheet = () => (fromFeed && sheet === "feed" ? nav("/teacher/feed") : setSheet(null));
  useEffect(() => { if (fromFeed && day.data?.items.length) { setStage("pick"); setSheet((v) => v ?? "feed"); } }, [fromFeed, day.data?.items.length]);
  const dayLine = date === today ? notes.data?.flatMap((n) => n.content.items).find((x) => x.key === "day")?.value ?? "" : "";
  useEffect(() => { if (sheet === "feed") setText((t) => t || dayLine); }, [sheet, dayLine]);
  const chosen = sheet === "home" ? sendable.filter((p) => !off[p.id]) : pick.map((id) => usable.find((p) => p.id === id)).filter((p): p is P => !!p);

  const qc = useQueryClient();
  /* 잘못 올린 사진 지우기. 서버가 모든 집과 교사 목록에서 내리고 파일은 나중에 치운다 */
  const removePhoto = async (id: string) => {
    await api(`/api/v1/class-photos/${id}`, { method: "DELETE" });
    await qc.invalidateQueries({ queryKey: ["class-photos"] });
    await day.refetch();
  };
  const doSend = async () => {
    const sentIds: string[] = [];
    setSendError("");
    try {
      for (const ids of chunk(sendIds, 20)) {
        await publish.mutateAsync(ids);
        sentIds.push(...ids);
      }
      setSheet(null); setOff({}); setDone(`${sendIds.length}장을 ${homes}가정 앨범에 보냈어요.`);
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        const faces = (error.details as { faces?: { photo_id?: string }[] } | undefined)?.faces ?? [];
        const blockedIds = [...new Set(faces.map((face) => face.photo_id).filter((id): id is string => !!id))];
        if (blockedIds.length) {
          setOff((current) => ({ ...current, ...Object.fromEntries([...sentIds, ...blockedIds].map((id) => [id, true])) }));
          const partial = sentIds.length ? `앞서 ${sentIds.length}장은 보냈어요. ` : "";
          setSendError(`${partial}확인할 얼굴 ${faces.length}개가 있는 사진 ${blockedIds.length}장은 제외했어요. 나머지를 다시 보내 주세요.`);
          return;
        }
        setSendError(error.message || "사진 상태가 바뀌었어요. 다시 확인해 주세요.");
        return;
      }
      setSendError(error instanceof Error ? error.message : "사진을 보내지 못했어요. 다시 시도해 주세요.");
    }
  };
  const doPost = async () => {
    setSendError("");
    const postIds = chosen.map((p) => p.id);
    if (!postIds.length) {
      setSendError("올릴 사진을 다시 골라 주세요.");
      return;
    }
    try {
      const files = await Promise.all(postIds.map(async (id, i) => {
        const p = items.find((x) => x.id === id)!;
        const blob = await (await fetch(await fetchBlobUrl(p.file_url))).blob();
        return new File([blob], `photo-${i + 1}.jpg`, { type: blob.type || "image/jpeg" });
      }));
      await post.mutateAsync({ body: text.trim(), files, tags: postIds.map((id) => groups.filter((g) => g.photo_ids.includes(id)).map((g) => g.child_id)) });
      setSheet(null); setPick([]);
      if (fromFeed) nav("/teacher/feed"); else setDone(`반 피드에 사진 ${files.length}장을 올렸어요.`);
    } catch {
      setSendError("반 피드에 올리지 못했어요. 다시 시도해 주세요.");
    }
  };

  /* 맨 위: 사진 AI가 실제로 한 일(0인 항목은 빼고) + 지금 할 일 하나 */
  const aiDid = processing ? [] : [blurry.length ? `흐린 사진 ${blurry.length}장 뺌` : "", groups.length ? `아이별로 나눔 ${groups.length}명` : "", review.length ? `확인할 얼굴 ${review.length}개` : ""].filter(Boolean);
  const aiLine = !items.length ? "아직 살펴본 사진이 없어요." : processing ? `사진 ${items.length}장을 살펴보고 있어요.` : `${dateLabel} 사진 ${items.length}장을 살펴봤어요.`;
  const todo = currentStep === 1 ? "사진을 올려 주세요" : processing ? "사진 정리가 끝나면 얼굴을 확인해 주세요" : review.length ? "사진 속 아이 이름을 확인해 주세요" : failed.length ? `정리하지 못한 사진 ${failed.length}장을 다시 올려 주세요` : usable.length ? "보낼 곳을 골라 주세요" : "보낼 수 있는 사진이 없어요";
  const home = sheet === "home";
  /* v2.css에 버튼 disabled 모양이 없어 흐리게만 */
  const dimIf = (ok: boolean) => (ok ? undefined : { opacity: 0.45 });

  useSheetBack(!!sheet, closeSheet);
  return (
    <>
      <header className="hd">
        <div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>사진</h1>{sent > 0 && <p className="sub num">가정에 보냄 {sent}장</p>}</div>
        {items.length > 0 && <button type="button" className="btn gray sm" style={{ marginTop: 28, flex: "none" }} onClick={() => setPickOpen(true)}>+ 올리기</button>}
      </header>
      <main className="main">
        {done && <p className="ai" role="status"><img src="/v2/on.svg" alt="" /><span>{done}</span></p>}
        <section className="card" aria-label={`${AGENT.photo}가 한 일과 지금 할 일`} style={{ gap: 10 }}>
          <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <img src="/v2/on.svg" alt="" style={{ width: 22, height: 22, flex: "none", marginTop: 1 }} />
            <p className="fn" style={{ margin: 0 }}><b>{AGENT.photo}</b> {aiLine}{failed.length > 0 && <> 이미 다시 올렸다면 그대로 두면 돼요.</>}</p>
          </div>
          {aiDid.length > 0 && <div className="chips">{aiDid.map((t) => <span key={t} className="chip num">{t}</span>)}</div>}
          <div className="row" style={{ gap: 10, alignItems: "center", borderRadius: 12, padding: "10px 12px", background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
            <div className="f1" style={{ minWidth: 0 }}>
              <p className="cap" style={{ fontWeight: 700, color: "var(--blue-ink)" }}>지금 할 일</p>
              <p className="hl" style={{ marginTop: 2 }}>{todo}</p>
            </div>
            {(currentStep === 1 || (currentStep === 3 && failed.length > 0)) && <button type="button" className="btn pri sm" style={{ flex: "none" }} onClick={() => setPickOpen(true)}>사진 고르기</button>}
            {currentStep === 2 && !processing && review.length > 0 && <Link to={`/teacher/photos/faces?return=upload${date === today ? "" : `&date=${date}`}`} className="btn pri sm" style={{ flex: "none" }}>얼굴 확인</Link>}
          </div>
        </section>

        <section ref={destinationRef} className="card tight" aria-label="사진 올리는 순서" style={{ gap: 0, paddingTop: 2, paddingBottom: 2, scrollMarginTop: 12, boxShadow: destinationStep && currentStep === 3 ? "inset 0 0 0 2px var(--blue)" : undefined }}>
          <Step n={1} title="사진 올리기" state={items.length ? "done" : "now"} note={items.length ? `${dateLabel} ${items.length}장 올렸어요` : "한 번에 20장까지 올릴 수 있어요"} />
          <div style={{ height: 1, background: "var(--sep)" }} />
          <Step n={2} title="사진 속 아이 확인" state={!items.length ? "wait" : processing || review.length ? "now" : "done"} note={!items.length ? "사진을 올린 뒤 확인해요" : processing ? `${AGENT.photo}가 얼굴을 살펴보고 있어요` : review.length ? `이름을 확인할 얼굴 ${review.length}개` : "확인을 마쳤어요"} />
          <div style={{ height: 1, background: "var(--sep)" }} />
          <Step n={3} title="보낼 곳 선택" state={currentStep === 3 ? "now" : "wait"} note={currentStep < 3 ? "얼굴 확인을 마치면 고를 수 있어요" : "고른 곳에 맞는 사진만 보여 드려요"} />
          {currentStep === 3 && (
            <div role="group" aria-label="보낼 곳" style={{ display: "grid", gap: 8, paddingBottom: 12 }}>
              {([
                { k: "home" as const, t: "가정에 보내기", who: "사진 속 아이 가정만 봐요", n: sendable.length ? `${sendable.length}장` : "사진 없음", ok: sendable.length > 0 },
                /* 12/23 반 피드는 보호자끼리만 보는 서버 규칙이라 선생님은 올릴 수 없다(403). 올리기 칸은 숨긴다 */
              ]).map((o) => (
                <button key={o.k} type="button" disabled={!o.ok} onClick={() => openSheet(o.k)} style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", padding: "12px 14px", borderRadius: 14, background: "var(--card)", boxShadow: "inset 0 0 0 1.5px var(--btn2)", ...dimIf(o.ok) }}>
                  <div className="f1" style={{ minWidth: 0 }}>
                    <p style={{ fontSize: 16, fontWeight: 700 }}>{o.t}</p>
                    <p className="cap">{o.who}</p>
                  </div>
                  <span className="cap num" style={{ color: "var(--blue-ink)", fontWeight: 700 }}>{o.n}</span>
                  <span aria-hidden style={{ color: "var(--ink3)", fontSize: 18 }}>›</span>
                </button>
              ))}
            </div>
          )}
        </section>
        <section aria-label={`${dateLabel} 모인 사진`} style={{ display: "grid", gap: 8 }}>
          <div className="sh">
            <h2>{dateLabel} 모인 사진 {items.length}</h2>
            {(d?.blurry.length ?? 0) > 0 && <button type="button" className="btn gray sm" onClick={() => setBack(blurry.length ? d!.blurry : [])}>{blurry.length ? "흐린 사진 다시 넣기" : "흐린 사진 빼기"}</button>}
          </div>
          {items.length ? <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
            {items.map((p, i) => { const t = tagOf(p); return <Thumb key={p.id} p={p} tag={t?.t} q={t?.q} dim={blurry.includes(p.id)} onClick={() => setView(i)} />; })}
            {upload.isPending && <span aria-busy style={{ aspectRatio: "1", borderRadius: 10, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }} />}
          </div> : !day.isLoading ? <p className="cap">{dateLabel} 올린 사진이 여기에 모여요.</p> : null}
        </section>
        <PastAlbum cls={cls} today={date} onOpen={(photos, i, albumDate) => setPast({ photos, i, date: albumDate })} />
      </main>

      {view !== null && <PhotoViewer photos={items} start={view} onClose={() => setView(null)} name={name} date={date === today ? undefined : date} remove={removePhoto} />}
      {pickOpen && <RecordSheet start="photo" date={date} onClose={() => setPickOpen(false)} />}
      {past && <PhotoViewer photos={past.photos} start={past.i} onClose={() => setPast(null)} name={name} date={past.date} remove={async (id) => { await removePhoto(id); setPast((v) => (v ? { ...v, photos: v.photos.filter((x) => x.id !== id) } : v)); }} />}
      {sheet && (
        <>
          <div className="scrim" onClick={closeSheet} />
          <div className="sheet" role="dialog" aria-label={home ? "가정에 보내기" : "반 피드에 올리기"} style={{ maxHeight: "92%", overflow: "auto" }}>
            <span className="grab" />
            <div className="row" style={{ gap: 6, alignItems: "center", flex: "none" }}>
              {stage === "confirm" && <button type="button" aria-label="사진 고르기로 돌아가기" onClick={() => { setSendError(""); setStage("pick"); }} style={{ width: 36, height: 36, flex: "none", display: "grid", placeItems: "center", marginLeft: -8 }}><Back /></button>}
              <div className="f1">
                <p className="hl dp" style={{ fontSize: 19 }}>{home ? "가정에 보내기" : "반 피드에 올리기"}</p>
                <p className="cap num">{stage === "pick" ? "4 / 5 · 사진 고르기" : `5 / 5 · 확인하고 ${home ? "보내기" : "올리기"}`}</p>
              </div>
              <button type="button" aria-label="닫기" onClick={closeSheet} style={{ fontSize: 24, lineHeight: 1, width: 36, flex: "none" }}>×</button>
            </div>

            {stage === "pick" ? (
              <>
                {home
                  ? <p className="ai" style={{ flex: "none" }}><img src="/v2/on.svg" alt="" /><span><b>{AGENT.photo}</b> 이름이 확인된 사진 {sendable.length}장을 모두 골라 두었어요. 뺄 사진만 눌러 주세요.</span></p>
                  : <p className="cap">올릴 사진을 순서대로 골라 주세요. 최대 10장이에요.</p>}
                <div style={{ flex: "none", display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
                  {home
                    ? sendable.map((p) => <Thumb key={p.id} p={p} tag={tagOf(p)?.t} on={!off[p.id]} dim={off[p.id]} onClick={() => { setSendError(""); setOff((o) => ({ ...o, [p.id]: !o[p.id] })); }} />)
                    : usable.map((p) => { const i = pick.indexOf(p.id); return <Thumb key={p.id} p={p} tag={tagOf(p)?.t} on={i >= 0} num={i >= 0 ? i + 1 : undefined} dim={i < 0 && pick.length >= 10} onClick={() => setPick((a) => (i >= 0 ? a.filter((x) => x !== p.id) : a.length < 10 ? [...a, p.id] : a))} />; })}
                </div>
                <button type="button" className="b1" style={{ position: "sticky", bottom: 0, flex: "none", ...dimIf(chosen.length > 0) }} disabled={!chosen.length} onClick={() => setStage("confirm")}>
                  {chosen.length ? `다음 · ${chosen.length}장` : home ? "보낼 사진을 골라 주세요" : "올릴 사진을 골라 주세요"}
                </button>
              </>
            ) : (
              <>
                <div style={{ display: "flex", gap: 6, overflowX: "auto", flex: "none" }} aria-label={`고른 사진 ${chosen.length}장`}>
                  {chosen.map((p) => <div key={p.id} style={{ width: 64, flex: "none" }}><Thumb p={p} /></div>)}
                </div>
                <div style={{ display: "grid", gap: 6, flex: "none" }}>
                  <p style={{ fontSize: 15, fontWeight: 700 }}>누가 볼 수 있나요?</p>
                  <div className="row" style={{ gap: 10, alignItems: "flex-start", borderRadius: 12, padding: 12, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
                    <span aria-hidden style={{ flex: "none", width: 18, height: 18, marginTop: 2, borderRadius: "50%", border: "5px solid var(--blue)", background: "var(--card)", boxSizing: "border-box" }} />
                    <div className="f1" style={{ minWidth: 0 }}>
                      <p className="num" style={{ fontWeight: 700 }}>{home ? `사진 속 아이 ${homes}가정만` : "반 보호자 모두"}</p>
                      <p className="cap">{home ? (homeNames.length ? `${names3(homeNames)} 가정 앨범에 보여요.` : "보낼 사진이 없어요. 사진을 다시 골라 주세요.") : "반 피드에 글과 함께 올라가요."}</p>
                    </div>
                  </div>
                </div>
                {home ? (
                  review.length > 0 && <p className="cap">확인할 얼굴이 남은 사진은 보내지 않아요.</p>
                ) : (
                  <>
                    <label className="cap" htmlFor="feed-body" style={{ fontWeight: 700, color: "var(--ink)" }}>글</label>
                    <textarea id="feed-body" className="srch" style={{ flex: "none", minHeight: 96, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder="오늘 있었던 일을 적어 주세요" />
                    {dayLine && text === dayLine && <p className="cap">알림장 '오늘 하루'에서 가져왔어요.</p>}
                  </>
                )}
                {sendError && <p className="cap" role="alert" style={{ color: "#B42318", fontWeight: 700 }}>{sendError}</p>}
                {home
                  ? <button type="button" className="b1" style={{ flex: "none", ...dimIf(!!sendIds.length && !publish.isPending) }} disabled={!sendIds.length || publish.isPending} onClick={doSend}>{publish.isPending ? "보내는 중" : `${sendIds.length}장 · ${homes}가정에 보내기`}</button>
                  : <button type="button" className="b1" style={{ flex: "none", ...dimIf(!!chosen.length && !!text.trim() && !post.isPending) }} disabled={!chosen.length || !text.trim() || post.isPending} onClick={doPost}>{post.isPending ? "올리는 중" : !text.trim() ? "글을 적어 주세요" : `${chosen.length}장 올리기`}</button>}
              </>
            )}
          </div>
        </>
      )}
    </>
  );
}
