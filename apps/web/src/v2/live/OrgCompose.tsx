import { useState } from "react";
import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { ApiError, api, fetchBlobUrl } from "@/api/client";
import type { PhotoDay } from "@/api/classPhotos";
import { MAX_PHOTOS, useCreatePost } from "@/api/feed";
import { PhotoFileError } from "@/lib/photoFile";
import { dropDraft, useDraft } from "@/lib/draft";
import { blockedFaces } from "./blockedFaces";
import { dayLong, thisWeek, useKids } from "./media";
import { Fail, LoadFailLine } from "./OnState";
import { Thumb, unsettled, type P } from "./PhotosV2";
import { Sheet } from "./ThreadActions";

/**
 * 원 소식 글쓰기(12/29 성주): 선생님이 모아 둔 반 사진을 골라 글과 함께 올린다. POST organizations/{org}/posts.
 * 서버 규칙(core/feed.visible): 아이가 표시된 사진은 그 아이 반 보호자와 교직원만, 표시가 없는 사진은 원 전체가 본다.
 * 선생님이 올린 원 소식 사진에는 서버가 아이를 스스로 붙이지 않아서, 표시를 꼭 같이 보내고 얼굴이 덜 정해진 사진은 고르지 못하게 한다.
 */
export const DRAFT = "compose.org.staff";

/** 올릴 수 없는 까닭. 없으면 올릴 수 있다 */
export function whyNot(p: P, day: PhotoDay, held: string[]) {
  if (p.status === "processing") return "정리 중";
  if (p.status === "blurry") return "흐림";
  if (p.status !== "ready" && p.status !== "published") return "정리 못함";
  if (unsettled(p) || day.review.some((r) => r.photo_id === p.id) || held.includes(p.id)) return "얼굴 확인";
  if (day.children.some((g) => g.photo_ids.includes(p.id))) return "";
  /* '없어요'는 얼굴이 없으면 사진에, 오검출 얼굴이 있으면 얼굴마다 저장돼요. */
  const empty = p.faces?.length ? p.faces.every((f) => !f.child_id && !!f.decided_by) : day.no_children?.includes(p.id);
  return empty ? "" : "아이 확인";
}

export default function OrgCompose({ org, cls, onClose, onDone }: { org: string; cls: string; onClose: () => void; onDone: () => void }) {
  const { today } = thisWeek();
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10));
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], enabled: !!cls, retry: false, staleTime: 0, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  const kids = useKids(true, cls);
  const post = useCreatePost({ kind: "org", id: org });
  const [body, setBody] = useDraft(DRAFT);
  const [pick, setPick] = useState<string[]>([]);
  const [notify, setNotify] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const list = days.map((d, i) => {
    const day = qs[i].data, held = blockedFaces(cls, d).map((b) => b.photo_id);
    return { d, photos: day ? (day.items as P[]).filter((p) => p.status !== "removed").map((p) => ({ p, why: whyNot(p, day, held), kids: day.children.filter((g) => g.photo_ids.includes(p.id)).map((g) => g.child_id) })) : [] };
  }).filter((x) => x.photos.length);
  const all = list.flatMap((x) => x.photos);
  /* 고른 뒤에 상태가 바뀐 사진은 빠진다 */
  const chosen = pick.map((id) => all.find((x) => x.p.id === id && !x.why)).filter((x) => !!x);
  const broken = qs.filter((q) => q.isError && !q.data);
  const toCheck = list.find((x) => x.photos.some((y) => y.why === "얼굴 확인" || y.why === "아이 확인"))?.d;
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "";
  const tag = (ids: string[]) => (!ids.length ? "아이 없음" : ids.length > 1 ? `${name(ids[0])} 외 ${ids.length - 1}` : name(ids[0]));
  const ready = !!body.trim() && !busy;

  const send = async () => {
    if (!ready) return;
    setBusy(true); setError("");
    try {
      const files = await Promise.all(chosen.map(async ({ p }, i) => {
        const url = await fetchBlobUrl(p.file_url);
        const blob = await (await fetch(url)).blob();
        URL.revokeObjectURL(url);
        return new File([blob], `photo-${i + 1}.jpg`, { type: blob.type || "image/jpeg" });
      }));
      await post.mutateAsync({ body: body.trim(), files, tags: chosen.map((x) => x.kids), notify });
      dropDraft(DRAFT);
      onDone();
    } catch (e) {
      setError(e instanceof PhotoFileError ? e.message : e instanceof ApiError && e.status === 403 ? "우리 원에만 글을 올릴 수 있어요." : "올리지 못했어요. 쓴 글은 그대로 있어요. 다시 눌러 주세요.");
      setBusy(false);
    }
  };

  return (
    <Sheet label="원 소식 쓰기" onClose={onClose} dirty={!!body.trim() || pick.length > 0}>
      <p className="hl" style={{ flex: "none", fontSize: 19 }}>원 소식 쓰기</p>
      <textarea className="srch" aria-label="글" maxLength={2000} value={body} onChange={(e) => setBody(e.target.value)} placeholder="학부모님께 전할 이야기를 적어 주세요"
        style={{ flex: "none", minHeight: 112, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} />
      <label className="row" style={{ flex: "none", gap: 8, minHeight: 44, cursor: "pointer" }}><input type="checkbox" checked={notify} disabled={busy} onChange={(e) => setNotify(e.target.checked)} />보호자에게 알림 보내기</label>
      <div style={{ flex: "none" }}><p style={{ fontWeight: 700 }}>모아 둔 사진</p><p className="cap">최근 7일 동안 올린 우리 반 사진이에요. {MAX_PHOTOS}장까지 고를 수 있고, 글만 올려도 돼요.</p></div>
      {broken.length > 0 && <LoadFailLine text="사진을 불러오지 못했어요" onRetry={() => broken.forEach((q) => void q.refetch())} />}
      {qs.some((q) => q.isLoading) ? <p className="cap" role="status">사진을 불러오고 있어요</p> : !list.length && !broken.length && <p className="cap">최근 7일 동안 올린 사진이 없어요.</p>}
      {list.map(({ d, photos }) => (
        <section key={d} aria-label={dayLong(d)} style={{ flex: "none", display: "grid", gap: 6 }}>
          <p className="cap" style={{ fontWeight: 700 }}>{d === today ? "오늘" : dayLong(d)}</p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
            {photos.map(({ p, why, kids: who }) => {
              if (why) return <Thumb key={p.id} p={p} tag={why} q="mute" dim />;
              const i = pick.indexOf(p.id);
              return <Thumb key={p.id} p={p} tag={tag(who)} on={i >= 0} num={i >= 0 ? i + 1 : undefined} dim={i < 0 && pick.length >= MAX_PHOTOS}
                onClick={() => { if (!busy) { setError(""); setPick((a) => (a.includes(p.id) ? a.filter((x) => x !== p.id) : a.length < MAX_PHOTOS ? [...a, p.id] : a)); } }} />;
            })}
          </div>
        </section>
      ))}
      {toCheck && <div className="row" style={{ flex: "none", gap: 10 }}><p className="cap f1">아이 확인이 남은 사진은 사진 화면에서 먼저 정리해 주세요.</p><Link replace to={`/teacher/photos${toCheck !== today ? `?date=${toCheck}` : ""}`} className="btn gray sm" style={{ flex: "none" }}>사진 화면</Link></div>}
      <div style={{ position: "sticky", bottom: 0, flex: "none", display: "grid", gap: 8, paddingTop: 8, background: "var(--card)", boxShadow: "0 48px 0 var(--card)" }}>
        <p role="status" className="cap">글은 원 전체 학부모님께 보여요.{chosen.some((x) => x.kids.length) && " 아이가 나온 사진은 우리 반 학부모님과 원 선생님들만 봐요."}</p>
        <button type="button" className="b1" disabled={!ready} onClick={() => void send()}>{busy ? "올리는 중" : !body.trim() ? "글을 적어 주세요" : chosen.length ? `사진 ${chosen.length}장과 올리기` : "올리기"}</button>
        {error && <Fail>{error}</Fail>}
      </div>
    </Sheet>
  );
}
