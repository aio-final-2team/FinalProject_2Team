import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { useClassPhotos, type PhotoDay } from "@/api/classPhotos";
import { ApiError, api } from "@/api/client";
import { useCreatePost, usePhotoUrl } from "@/api/feed";
import { fetchBlobUrl } from "@/api/client";
import { Back, Check } from "./Icons";
import { dayLong, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";
import RecordSheet from "./RecordSheet";

/**
 * 사진(v2, 12/22 이름 바꿈 · 지난 6일 앨범 추가) · 12/21 성주: 올린 사진은 알림장·가정에 보내기·반 피드에 쓰인다. 한 화면에서 헷갈리지 않게, 페이지 이동은 줄인다.
 * 위에서부터: 사진 AI가 정리한 결과(흐린 사진·아이별·확실치 않은 얼굴) → 얼굴 확인(선생님 할 일) → [가정에 보내기] [반 피드에 올리기](각각 시트) → 오늘 모인 사진.
 * API: GET/POST classrooms/{id}/class-photos(PhotoDay), POST .../class-photos/publish {photo_ids ≤20}(사진에 붙은 아이 가정만),
 *      POST classrooms/{id}/posts(글+파일). 서버에 사진 시각·비슷한 사진 묶음이 없어 시간별 묶음은 넣지 않았다.
 */
type P = { id: string; status: string; file_url: string; faces?: ViewFace[] };

/** 지난 6일 앨범(12/22 성주 B안). 날짜를 주는 API가 없어 하루씩 GET class-photos?taken_on=. 사진이 있는 날만 날짜 묶음으로 */
function PastAlbum({ cls, today, onOpen }: { cls: string; today: string; onOpen: (photos: P[], i: number) => void }) {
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
            {g.items.map((p, i) => <Thumb key={p.id} p={p} onClick={() => onOpen(g.items, i)} />)}
          </div>
        </div>
      ))}
    </>
  );
}

function Thumb({ p, tag, q, on, dim, onClick }: { p: P; tag?: string; q?: boolean; on?: boolean; dim?: boolean; onClick?: () => void }) {
  const url = usePhotoUrl(p.file_url);
  const body = (
    <>
      {url.data ? <img src={url.data} alt="" style={{ width: "100%", aspectRatio: "1", objectFit: "cover", borderRadius: 10, display: "block", opacity: dim ? 0.35 : 1 }} /> : <span style={{ display: "block", aspectRatio: "1", borderRadius: 10, background: "var(--fill)" }} />}
      {tag && <span style={{ position: "absolute", left: 5, bottom: 5, fontSize: 11, fontWeight: 700, padding: "1px 6px", borderRadius: 6, background: q ? "var(--blue)" : "rgba(255,255,255,.92)", color: q ? "#fff" : "var(--ink)" }}>{tag}</span>}
      {on !== undefined && <span style={{ position: "absolute", top: 5, right: 5, width: 22, height: 22, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue)" : "rgba(0,0,0,.25)", border: on ? 0 : "1.5px solid #fff" }}>{on && <Check />}</span>}
    </>
  );
  return onClick ? <button type="button" onClick={onClick} style={{ position: "relative", display: "block" }} aria-pressed={on}>{body}</button> : <div style={{ position: "relative" }}>{body}</div>;
}

const chunk = <T,>(a: T[], n: number) => Array.from({ length: Math.ceil(a.length / n) }, (_, i) => a.slice(i * n, i * n + n));

export default function PhotosV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const { day, upload, publish } = useClassPhotos(cls, today);
  const kids = useKids();
  const notes = useTodayNotes();
  const post = useCreatePost({ kind: "class", id: cls });
  /* 12/22 올리기는 기록 시트의 사진 고르기(번호 격자)와 같은 흐름 하나로 */
  const [pickOpen, setPickOpen] = useState(false);
  const [back, setBack] = useState<string[]>([]); /* 흐린 사진 중 선생님이 다시 넣은 것 */
  const [sheet, setSheet] = useState<"home" | "feed" | null>(null);
  const [off, setOff] = useState<Record<string, boolean>>({});
  const [pick, setPick] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [done, setDone] = useState("");
  const [sendError, setSendError] = useState("");
  const [view, setView] = useState<number | null>(null);
  const [q] = useSearchParams();
  const nav = useNavigate();
  const fromFeed = q.get("feed") === "1";
  useEffect(() => { void day.refetch(); }, []); // eslint-disable-line react-hooks/exhaustive-deps -- 얼굴 확인에서 돌아오면 새로 받는다

  const d = day.data;
  const items = (d?.items ?? []) as P[];
  const blurry = (d?.blurry ?? []).filter((id) => !back.includes(id));
  const review = (d?.review ?? []).filter((r) => r.decision === "ambiguous") as { id: string; photo_id: string }[];
  const groups = d?.children ?? [];
  const [past, setPast] = useState<{ photos: P[]; i: number } | null>(null);
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "";
  const whoIn = (pid: string) => groups.filter((g) => g.photo_ids.includes(pid)).map((g) => name(g.child_id)).filter(Boolean);
  const tagOf = (p: P) => {
    if (blurry.includes(p.id)) return { t: "흐림" };
    if (review.some((r) => r.photo_id === p.id)) return { t: "확인 필요", q: true };
    const w = whoIn(p.id);
    if (!w.length) return p.status === "processing" ? { t: "정리 중" } : undefined;
    return { t: w.length > 1 ? `${w[0]} 외 ${w.length - 1}` : w[0] };
  };
  const usable = items.filter((p) => !blurry.includes(p.id));
  /* 가정에 보내기 후보: 이름이 붙었고 아직 확인할 얼굴이 없고 안 보낸 사진 */
  const sendable = usable.filter((p) => p.status !== "published" && whoIn(p.id).length > 0 && !review.some((r) => r.photo_id === p.id));
  const sent = items.filter((p) => p.status === "published").length;
  const homes = new Set(groups.filter((g) => g.photo_ids.some((id) => sendable.some((p) => p.id === id && !off[id]))).map((g) => g.child_id)).size;
  const sendIds = sendable.filter((p) => !off[p.id]).map((p) => p.id);
  useEffect(() => { if (fromFeed && day.data?.items.length) setSheet((v) => v ?? "feed"); }, [fromFeed, day.data?.items.length]);
  const dayLine = notes.data?.flatMap((n) => n.content.items).find((x) => x.key === "day")?.value ?? "";
  useEffect(() => { if (sheet === "feed") setText((t) => t || dayLine); }, [sheet, dayLine]);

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
    const files = await Promise.all(pick.map(async (id, i) => {
      const p = items.find((x) => x.id === id)!;
      const blob = await (await fetch(await fetchBlobUrl(p.file_url))).blob();
      return new File([blob], `photo-${i + 1}.jpg`, { type: blob.type || "image/jpeg" });
    }));
    await post.mutateAsync({ body: text.trim(), files, tags: pick.map((id) => groups.filter((g) => g.photo_ids.includes(id)).map((g) => g.child_id)) });
    setSheet(null); setPick([]);
    if (fromFeed) nav("/teacher/feed"); else setDone(`반 피드에 사진 ${files.length}장을 올렸어요.`);
  };

  return (
    <>
      <header className="hd">
        <div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>사진</h1>{sent > 0 && <p className="sub num">가정에 보냄 {sent}장</p>}</div>
        <div className="acts"><button type="button" className="btn gray sm" onClick={() => setPickOpen(true)}>+ 올리기</button></div>
      </header>
      <main className="main">
        {done && <p className="ai" role="status"><img src="/v2/on.svg" alt="" /><span>{done}</span></p>}
        {items.length > 0 ? (
          <>
            <section className="card" style={{ gap: 0 }} aria-label="사진 AI가 정리한 결과">
              <p className="ai" style={{ marginBottom: 6 }}><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b> · {items.length}장 정리</span></p>
              <Done n={`${blurry.length}장`} t={blurry.length ? "흐린 사진 뺌" : "흐린 사진 없음"}
                act={(d?.blurry ?? []).length > 0 ? <button type="button" className="btn sm" onClick={() => setBack(blurry.length ? d!.blurry : [])}>{blurry.length ? "다시 넣기" : "다시 빼기"}</button> : null} />
              <Done n={`${groups.length}명`} t="아이별로 나눔" />
              <Done n={`${review.length}개`} t={review.length ? "확인할 얼굴" : "확인할 얼굴 없음"} />
              <Done n="알림장" t="활동 사진으로 씀" />
            </section>
            {review.length > 0 && (
              <Link to="/teacher/photos/faces" className="card" style={{ flexDirection: "row", alignItems: "center", gap: 12, boxShadow: "inset 0 0 0 2px var(--blue)" }}>
                <div className="f1"><p style={{ fontWeight: 700 }}>누구인지 골라 주세요 {review.length}</p></div>
                <span style={{ color: "var(--blue)", fontWeight: 700 }}>›</span>
              </Link>
            )}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <button type="button" className="btn" style={{ height: "auto", padding: 12, flexDirection: "column", alignItems: "flex-start", gap: 2 }} onClick={() => { setOff({}); setSendError(""); setSheet("home"); }}>
                <b>가정에 보내기</b><span className="cap" style={{ color: "var(--blue-ink)" }}>{sendable.length ? `${sendable.length}장 대기` : "보낼 사진이 없어요"}</span>
              </button>
              <button type="button" className="btn" style={{ height: "auto", padding: 12, flexDirection: "column", alignItems: "flex-start", gap: 2 }} onClick={() => setSheet("feed")}>
                <b>반 피드에 올리기</b><span className="cap" style={{ color: "var(--blue-ink)" }}>반 보호자 모두</span>
              </button>
            </div>
            <div className="sh"><h2>오늘 모인 사진 {items.length}</h2></div>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
              {items.map((p, i) => { const t = tagOf(p); return <Thumb key={p.id} p={p} tag={t?.t} q={t?.q} dim={blurry.includes(p.id)} onClick={() => setView(i)} />; })}
              {upload.isPending && <span aria-busy style={{ aspectRatio: "1", borderRadius: 10, background: "var(--fill)" }} />}
            </div>
          </>
        ) : !day.isLoading && (
          <section className="card" style={{ alignItems: "center", textAlign: "center", padding: 28 }}>
            <p className="hl">사진이 아직 없어요</p>
            <p className="cap">올려도 보내기 전엔 가정에 보이지 않아요.</p>
            <button type="button" className="b1" style={{ alignSelf: "stretch" }} onClick={() => setPickOpen(true)}>사진 올리기</button>
          </section>
        )}
        <PastAlbum cls={cls} today={today} onOpen={(photos, i) => setPast({ photos, i })} />
      </main>

      {view !== null && <PhotoViewer photos={items} start={view} onClose={() => setView(null)} name={name} />}
      {pickOpen && <RecordSheet start="photo" onClose={() => setPickOpen(false)} />}
      {past && <PhotoViewer photos={past.photos} start={past.i} onClose={() => setPast(null)} name={name} />}
      {sheet && (
        <>
          <div className="scrim" onClick={() => (fromFeed && sheet === "feed" ? nav("/teacher/feed") : setSheet(null))} />
          {sheet === "home" ? (
            <div className="sheet" role="dialog" aria-label="가정에 보내기">
              <span className="grab" />
              <p className="hl dp" style={{ fontSize: 19 }}>가정에 보내기</p>
              <p className="ai"><img src="/v2/on.svg" alt="" /><span><b>사진 AI</b> · 이름이 붙은 사진 {sendable.length}장을 골라 두었어요. 뺄 사진만 눌러 주세요.</span></p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4,1fr)", gap: 4, maxHeight: 260, overflow: "auto" }}>
                {sendable.map((p) => <Thumb key={p.id} p={p} tag={tagOf(p)?.t} on={!off[p.id]} dim={off[p.id]} onClick={() => { setSendError(""); setOff((o) => ({ ...o, [p.id]: !o[p.id] })); }} />)}
              </div>
              <p className="cap">사진 속 아이 가정에만 보여요.{review.length ? " 확인할 얼굴이 있는 사진은 빠져요." : ""}</p>
              {sendError && <p className="cap" role="alert" style={{ color: "#B42318", fontWeight: 700 }}>{sendError}</p>}
              <button type="button" className="b1" disabled={!sendIds.length || publish.isPending} onClick={doSend}>{publish.isPending ? "보내는 중" : `${sendIds.length}장 · ${homes}가정에 보내기`}</button>
            </div>
          ) : (
            <div className="sheet" role="dialog" aria-label="반 피드에 올리기">
              <span className="grab" />
              <p className="hl dp" style={{ fontSize: 19 }}>반 피드에 올리기</p>
              <p className="cap">반 보호자 모두 봐요 · 최대 10장</p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4,1fr)", gap: 4, maxHeight: 200, overflow: "auto" }}>
                {usable.map((p) => { const i = pick.indexOf(p.id); return <Thumb key={p.id} p={p} on={i >= 0} dim={i < 0 && pick.length >= 10} onClick={() => setPick((a) => (i >= 0 ? a.filter((x) => x !== p.id) : a.length < 10 ? [...a, p.id] : a))} />; })}
              </div>
              <label className="cap" htmlFor="feed-body">글</label>
              <textarea id="feed-body" className="srch" style={{ minHeight: 88, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder="오늘 있었던 일을 적어 주세요" />
              {dayLine && text === dayLine && <p className="cap">알림장 '오늘 하루'에서 가져왔어요.</p>}
              <button type="button" className="b1" disabled={!pick.length || !text.trim() || post.isPending} onClick={doPost}>{post.isPending ? "올리는 중" : `${pick.length}장 올리기`}</button>
            </div>
          )}
        </>
      )}
    </>
  );
}

function Done({ n, t, m, act }: { n: string; t: string; m?: string; act?: React.ReactNode }) {
  return (
    <div className="row" style={{ gap: 10, alignItems: "flex-start", padding: "8px 0", borderTop: "1px solid var(--sep)" }}>
      <b className="dp num" style={{ fontSize: n.length > 3 ? 15 : 19, minWidth: 44, color: "var(--blue)" }}>{n}</b>
      <div className="f1"><p style={{ fontWeight: 700 }}>{t}</p>{m && <p className="cap">{m}</p>}</div>
      {act}
    </div>
  );
}
