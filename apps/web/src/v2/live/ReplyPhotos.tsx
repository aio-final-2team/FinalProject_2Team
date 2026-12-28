import { useState } from "react";
import { Link } from "react-router";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { publishPhotos, type PhotoDay } from "@/api/classPhotos";
import { addBlocked, blockedFaces, type BlockedFace } from "./blockedFaces";
import { dayLong, thisWeek, useKids } from "./media";
import { Fail, LoadFailLine } from "./OnState";
import { chunk, reachOf, Thumb, unsettled, type P } from "./PhotosV2";
import { Sheet } from "./ThreadActions";

/** 받침이 있으면 '하람이네', 없으면 '로아네' */
const house = (name: string) => `${name}${(name.charCodeAt(name.length - 1) - 0xac00) % 28 > 0 ? "이네" : "네"}`;

/**
 * 답장하면서 앨범에 사진 보내기: 이미 등록된 사진 가운데 이 글의 아이 얼굴이 붙은 것을 고른다. 답장 글은 따로 보낸다.
 * 오늘 사진이 있으면 오늘 것만, 하나도 없을 때만 지난 6일을 날짜와 같이 보인다.
 * 받는 집은 사진 화면과 같은 앨범 규칙이다(같이 나온 아이 집도 받는다). 답장한 집에만 간다고 오해하지 않게 누르기 전에 받는 집을 보인다.
 * 얼굴 확인이 남은 사진은 반 모든 집으로 넓어질 수 있어 여기서 보내지 않고 사진 화면으로 안내한다.
 */
export default function ReplyPhotos({ cls, child, childName, onClose, onLeave, onSent }: { cls: string; child: string; childName: string; onClose: () => void; onLeave: () => void; onSent: (n: number) => void }) {
  const qc = useQueryClient();
  const { today } = thisWeek();
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => new Date(Date.parse(`${today}T00:00:00Z`) - n * 86400_000).toISOString().slice(0, 10));
  const qs = useQueries({ queries: days.map((d) => ({ queryKey: ["class-photos", cls, d], retry: false, staleTime: 0, queryFn: () => api<PhotoDay>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${d}`) })) });
  const kids = useKids(true, cls);
  const [sel, setSel] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const groups = qs.flatMap((q) => q.data?.children ?? []);
  const name = (id: string) => (id === child && childName) || (kids.data?.find((k) => k.id === id)?.display_name ?? "");
  const week = days.map((d, i) => {
    const day = qs[i].data, held = blockedFaces(cls, d);
    const mine = day?.children.find((g) => g.child_id === child)?.photo_ids ?? [];
    const check = (p: P) => unsettled(p) || !!day?.review.some((r) => r.photo_id === p.id) || held.some((b) => p.faces?.some((f) => f.id === b.face_id));
    /* 고를 수 없는 까닭. 없으면 고를 수 있는 사진 */
    const why = (p: P) => p.status === "published" ? "앨범에 있어요" : p.status === "processing" ? "정리 중" : p.status === "blurry" ? "흐림" : p.status !== "ready" ? "정리 못함" : check(p) ? "얼굴 확인" : "";
    return { d, photos: ((day?.items ?? []) as P[]).filter((p) => mine.includes(p.id) && p.status !== "removed").map((p) => ({ p, why: why(p) })) };
  }).filter((x) => x.photos.length);
  const now = week.filter((x) => x.d === today), list = now.length ? now : week;
  const need = [...(now.length ? qs.slice(0, 1) : qs), kids], broken = need.filter((q) => q.isError && !q.data); /* 오늘 것만 보일 땐 지난 날을 기다리지 않는다 */
  const toCheck = list.find((x) => x.photos.some((y) => y.why === "얼굴 확인"))?.d;
  const free = list.some((x) => x.photos.some((y) => !y.why));
  const chosen = list.flatMap((x) => x.photos).filter((y) => !y.why && sel.includes(y.p.id)).map((y) => y.p);
  const reach = reachOf(chosen, groups, kids.data ?? []), others = [...reach].filter((id) => id !== child);
  const tag = (p: P) => { const n = groups.filter((g) => g.photo_ids.includes(p.id)).length - 1; return n > 0 ? `${name(child)} 외 ${n}` : name(child); };

  const send = async () => {
    setBusy(true); setError("");
    let n = 0, at = "";
    try {
      for (const { d, photos } of list) for (const ids of chunk(photos.filter((y) => chosen.includes(y.p)).map((y) => y.p.id), 20)) {
        await publishPhotos(cls, at = d, ids);
        n += ids.length;
      }
      onSent(n);
    } catch (e) {
      const known = e instanceof ApiError && e.status < 500;
      const faces = ((known && e.status === 409 && (e.details as { faces?: BlockedFace[] } | undefined)?.faces) || []).filter((f) => f.photo_id && f.face_id);
      if (faces.length) addBlocked(cls, at, faces);
      setError(`${n ? `앞서 ${n}장은 보냈어요. ` : ""}${faces.length ? `얼굴 확인이 남은 사진 ${new Set(faces.map((f) => f.photo_id)).size}장은 뺐어요.` : (known && e.message) || "사진을 보내지 못했어요. 다시 눌러 주세요."}`);
    }
    await qc.invalidateQueries({ queryKey: ["class-photos", cls] });
    setBusy(false);
  };

  const photosPage = toCheck && <Link replace to={`/teacher/photos${toCheck !== today ? `?date=${toCheck}` : ""}`} onClick={onLeave} className="btn gray sm" style={{ flex: "none" }}>사진 화면</Link>;
  return (
    <Sheet label="등록된 사진에서 골라 앨범에 보내기" onClose={onClose}>
      <div style={{ flex: "none" }}><p className="hl" style={{ fontSize: 19 }}>등록된 사진에서 골라 앨범에 보내기</p><p className="fn" style={{ marginTop: 4 }}>{name(child)} 얼굴이 있는 사진 중에서 골라요. 새로 찍거나 올리지 않아도 돼요. 고른 사진은 가정 앨범으로 가고, 답장은 따로 보내요.</p></div>
      {broken.length > 0 ? <LoadFailLine text="사진을 불러오지 못했어요" onRetry={() => broken.forEach((q) => void q.refetch())} />
        : need.some((q) => q.isLoading) ? <p className="fn" role="status">사진을 불러오고 있어요</p>
        : !list.length ? <p>이 아이 얼굴이 붙은 최근 사진이 없어요. 답장은 글로만 보내도 돼요.</p>
        : <>
          {list.map(({ d, photos }) => (
            <section key={d} aria-label={dayLong(d)} style={{ flex: "none", display: "grid", gap: 6 }}>
              <p className="cap" style={{ fontWeight: 700 }}>{d === today ? "오늘" : dayLong(d)}</p>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(3,1fr)", gap: 4 }}>
                {photos.map(({ p, why }) => why ? <Thumb key={p.id} p={p} tag={why} q="mute" dim={p.status !== "published"} />
                  : <Thumb key={p.id} p={p} tag={tag(p)} on={sel.includes(p.id)} onClick={() => { if (busy) return; setError(""); setSel((a) => (a.includes(p.id) ? a.filter((x) => x !== p.id) : [...a, p.id])); }} />)}
              </div>
            </section>
          ))}
          {toCheck && <div className="row" style={{ flex: "none", gap: 10 }}><p className="fn f1">얼굴 확인이 남은 사진은 사진 화면에서 먼저 정리해 주세요</p>{photosPage}</div>}
          <div style={{ position: "sticky", bottom: 0, flex: "none", display: "grid", gap: 8, paddingTop: 8, background: "var(--card)" }}>
            {chosen.length > 0 && <p role="status" className="num" style={{ fontWeight: 700 }}>{others.length ? `${house(name(child))} 말고 ${others.length}집도 받아요(${others.map(name).filter(Boolean).join("·")})` : `${house(name(child))}만 받아요`}</p>}
            <button type="button" className="b1" disabled={!chosen.length || busy} onClick={send}>{busy ? "보내는 중" : chosen.length ? `${chosen.length}장 앨범에 보내기` : free ? "보낼 사진을 골라 주세요" : "지금 보낼 수 있는 사진이 없어요"}</button>
            {error && <Fail>{error}</Fail>}
          </div>
        </>}
    </Sheet>
  );
}
