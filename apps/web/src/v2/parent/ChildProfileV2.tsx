/* 학부모 v2 · 아이 앨범(프로필형). 12/22 성주: 아이 사진·성장 앨범은 인스타 프로필처럼 따로, 선생님에게 받은 내 아이 사진을 쉽게 올리기.
   사진은 선생님이 얼굴을 확인한 내 아이 사진(useAlbum + child_id)과, 선생님이 가정에 보낸 반 사진(/class-photos, 12/24 QA P2).
   반 사진 응답에는 아이 ID가 없고 반 ID만 있어서 고른 아이의 반 것만 보인다(같은 반 형제는 함께 보임). 올리기는 우리 반에만(다른 아이 얼굴이 반 밖으로 나가지 않게).
   사진은 원본 비율이 다 보이게(contain). 새 API 없음: 받은 사진 파일을 그대로 글쓰기에 붙인다. */
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fetchBlobUrl } from "@/api/client";
import { onePerFile, useFamilyClassPhotos } from "@/api/classPhotos";
import { useConsents } from "@/api/consents";
import { MAX_PHOTOS, useAlbum, type Photo } from "@/api/feed";
import { kstDate, kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { useSheetBack } from "@/components/useSheetBack";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { nameI } from "@/domain/notes";
import { GrowthVideoCard } from "@/features/feed/GrowthVideoCard";
import { useSession } from "@/app/session";
import { ComposeV2 } from "./ComposeV2";
import { Ic } from "./ParentV2Layout";
import { md, useChild } from "./data";
import { BState } from "./BState";
import { KidPick } from "./KidPick";

const month = (d: string) => d.slice(0, 7);
const monthLabel = (m: string) => `${Number(m.slice(5, 7))}월`;

export default function ChildProfileV2() {
  const { user } = useSession();
  const { child, kids } = useChild();
  const qc = useQueryClient();
  const lane = child ? { kind: "class" as const, id: child.classroom_id } : undefined;
  const album = useAlbum(lane, child?.id);
  const sent = useFamilyClassPhotos();
  const photos = useMemo(() => {
    const mine = (album.data ?? []).filter((p) => !p.media_type || p.media_type.startsWith("image/"));
    /* 선생님이 보낸 사진은 찍은 날 기준으로 같은 칸에 섞는다 */
    const fromTeacher: Photo[] = (sent.data ?? [])
      .filter((p) => (!p.classroom_id || p.classroom_id === child?.classroom_id) && (!p.media_type || p.media_type.startsWith("image/")))
      .map((p) => ({ ...p, post_id: "", created_at: `${p.taken_on}T09:00:00+09:00` }));
    const seen = new Set(mine.map((p) => p.id));
    return onePerFile([...mine, ...fromTeacher.filter((p) => !seen.has(p.id))]).sort((a, b) => +new Date(b.created_at) - +new Date(a.created_at));
  }, [album.data, sent.data, child?.classroom_id]);
  const [tab, setTab] = useState<"photo" | "video">("photo");
  const [m, setM] = useState<string>("all");
  const [selecting, setSelecting] = useState(false);
  const [sel, setSel] = useState<string[]>([]);
  const [view, setView] = useState<number | null>(null);
  const [preparing, setPreparing] = useState(false);
  const [prepErr, setPrepErr] = useState("");
  const [compose, setCompose] = useState<File[] | null>(null);
  const closeCompose = () => { setCompose(null); setSelecting(false); setSel([]); };
  /* 사진 크게 보기에서 글쓰기로 바로 넘어가서 뒤로 칸을 하나로 같이 쓴다 */
  useSheetBack(view !== null || !!compose, () => (compose ? closeCompose() : setView(null)));

  const name = child ? nameI(child.display_name) : "우리 아이";
  const room = child?.classroom_name ?? "우리 반";
  const months = useMemo(() => [...new Set(photos.map((p) => month(kstDay(p.created_at))))], [photos]);
  const shown = m === "all" ? photos : photos.filter((p) => month(kstDay(p.created_at)) === m);
  const week = photos.filter((p) => kstDay(p.created_at) >= kstDate(-6)).length;
  const thisMonth = photos.filter((p) => month(kstDay(p.created_at)) === month(kstDate(0))).length;
  const cover = photos[0];

  /* 받은 사진 파일을 그대로 글쓰기에 붙인다 */
  const share = async (list: Photo[]) => {
    setPreparing(true); setPrepErr("");
    try {
      const files = await Promise.all(list.slice(0, MAX_PHOTOS).map(async (p) => {
        const url = await qc.fetchQuery({ queryKey: ["photo", p.file_url], queryFn: () => fetchBlobUrl(p.file_url), staleTime: Infinity });
        const blob = await (await fetch(url)).blob();
        const type = blob.type || "image/jpeg";
        return new File([blob], `yuchion-${p.id}.${type.split("/")[1] ?? "jpg"}`, { type });
      }));
      setView(null); setCompose(files);
    } catch {
      setPrepErr("사진을 불러오지 못했어요. 다시 눌러 주세요.");
    } finally { setPreparing(false); }
  };
  const toggle = (id: string) => setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length < MAX_PHOTOS ? [...s, id] : s));

  return (
    <>
      <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 2 }}>
        <div className="between">
          <Link className="back" to="/parent/feed">{Ic.back}피드</Link>
          {tab === "photo" && photos.length > 0 && (
            <button type="button" className="textbtn" onClick={() => { setSelecting((v) => !v); setSel([]); }}>{selecting ? "취소" : "골라서 올리기"}</button>
          )}
        </div>
      </header>
      <main className="body" style={selecting ? { paddingBottom: "calc(190px + env(safe-area-inset-bottom))" } : undefined}>
        {/* 아이를 바꾸면 앞 아이의 달·고른 사진을 비운다. 올릴 사진을 준비하는 동안은 바꾸지 못한다(앞 아이 사진이 새 아이 글에 붙지 않게) */}
        <KidPick disabled={preparing} onPick={() => { setM("all"); setSelecting(false); setSel([]); setView(null); setPrepErr(""); }} />
        <section className="prof" aria-label={`${name} 프로필`}>
          <span className="prof-av">{cover ? <AuthPhoto photo={cover} alt="" className="photo" /> : <span className="photo b" />}</span>
          <div className="prof-stats">
            <div><b>{photos.length}</b><span>사진</span></div>
            <div><b>{week}</b><span>이번 주</span></div>
            <div><b>{thisMonth}</b><span>이번 달</span></div>
          </div>
        </section>
        <div style={{ margin: "-4px 4px 0" }}>
          <h1 className="prof-name">{name} 사진</h1>
          <p className="small" style={{ margin: "2px 0 0" }}>{room}</p>
          {/* 둘째 문장은 #767(단체 사진은 반 모든 집이 받음)이 develop에 들어간 뒤에 맞는 말이다. 그보다 먼저 올리지 않는다 */}
          <p className="small" style={{ margin: "2px 0 0", wordBreak: "keep-all" }}>{name}가 나온 사진이 모여요. 반 단체 사진도 함께 보일 수 있어요.</p>
        </div>
        {child && <FaceRow childId={child.id} name={name} />}

        {SHOW_OPTIONAL_FEATURES && (
          <div className="segtabs" role="tablist" aria-label="사진과 영상 고르기">
            <button type="button" role="tab" aria-selected={tab === "photo"} onClick={() => setTab("photo")}>사진</button>
            <button type="button" role="tab" aria-selected={tab === "video"} onClick={() => { setTab("video"); setSelecting(false); setSel([]); }}>성장 영상</button>
          </div>
        )}

        {tab === "video" ? (child && <GrowthVideoCard key={child.id} childId={child.id} viewerId={user?.id} childName={name} />) : album.isPending ? <div className="skel" /> : album.isError ? (
          <BState face="sorry"><h3>사진을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => album.refetch()}>다시 불러오기</button></BState>
        ) : !photos.length ? (
          <BState face="guide"><h3>아직 올라온 사진이 없어요</h3><p className="muted">선생님이 {name} 사진을 올리면 여기에 모여요.</p></BState>
        ) : (
          <>
            {months.length > 1 && (
              <div className="hl" role="group" aria-label="달별로 보기">
                {["all", ...months].map((k) => {
                  const first = k === "all" ? cover : photos.find((p) => month(kstDay(p.created_at)) === k);
                  return (
                    <button key={k} type="button" className="hl-item" aria-pressed={m === k} onClick={() => setM(k)}>
                      <span className="hl-ring">{first ? <AuthPhoto photo={first} alt="" className="photo" /> : <span className="photo" />}</span>
                      {k === "all" ? "전체" : monthLabel(k)}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="pgrid" role="list" aria-label={`${name} 사진 ${shown.length}장`}>
              {shown.map((p, i) => {
                const n = sel.indexOf(p.id);
                return (
                  <button key={p.id} type="button" role="listitem" className={`pgrid-it${n >= 0 ? " on" : ""}`} aria-pressed={selecting ? n >= 0 : undefined} aria-label={`${md(kstDay(p.created_at))} 사진${selecting ? (n >= 0 ? `, ${n + 1}번째로 고름` : "") : ""}`} onClick={() => (selecting ? toggle(p.id) : setView(i))}>
                    <AuthPhoto photo={p} alt="" className="photo sq whole" fit="contain" />
                    {selecting && <span className="pgrid-ck" aria-hidden>{n >= 0 ? n + 1 : ""}</span>}
                  </button>
                );
              })}
            </div>
          </>
        )}
      </main>

      {selecting && (
        <div className="dock">
          <p className="why">{sel.length ? `${sel.length}장 골랐어요 · 우리 반 보호자와 선생님에게 보여요` : `올릴 사진을 골라 주세요 (최대 ${MAX_PHOTOS}장)`}</p>
          {prepErr && <p className="err" role="alert">{prepErr}</p>}
          <button type="button" className="btn primary wide" disabled={!sel.length || preparing} onClick={() => share(photos.filter((p) => sel.includes(p.id)))}>{preparing ? "사진 준비 중" : `우리 반에 올리기${sel.length ? ` (${sel.length})` : ""}`}</button>
        </div>
      )}

      {view !== null && shown[view] && (
        <Viewer photos={shown} index={view} onIndex={setView} onClose={() => setView(null)} busy={preparing} err={prepErr} onShare={(p) => share([p])} />
      )}

      {compose && child && (
        <ComposeV2 lane={lane} laneLabel={`${room} 소식`} kids={kids} initialFiles={compose} initialKids={[child.id]} onClose={closeCompose} />
      )}
    </>
  );
}

function Viewer({ photos, index, onIndex, onClose, onShare, busy, err }: { photos: Photo[]; index: number; onIndex: (i: number) => void; onClose: () => void; onShare: (p: Photo) => void; busy: boolean; err: string }) {
  const p = photos[index];
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft" && index > 0) onIndex(index - 1);
      if (e.key === "ArrowRight" && index < photos.length - 1) onIndex(index + 1);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [index, photos.length, onClose, onIndex]);
  return (
    <div className="pview" role="dialog" aria-modal="true" aria-label="사진 크게 보기">
      <div className="pview-top">
        <button type="button" onClick={onClose} aria-label="닫기">{Ic.close}</button>
        <span>{md(kstDay(p.created_at))} · {index + 1}/{photos.length}</span>
        <span style={{ width: 44 }} />
      </div>
      <div className="pview-img">
        <AuthPhoto key={p.id} photo={p} alt={`${md(kstDay(p.created_at))} 사진`} className="pview-photo" fit="contain" />
        {index > 0 && <button type="button" className="pview-nav l" aria-label="이전 사진" onClick={() => onIndex(index - 1)}>{Ic.prev}</button>}
        {index < photos.length - 1 && <button type="button" className="pview-nav r" aria-label="다음 사진" onClick={() => onIndex(index + 1)}>{Ic.next}</button>}
      </div>
      <div className="pview-bot">
        {err && <p className="err" role="alert" style={{ color: "#ffb3b3" }}>{err}</p>}
        <button type="button" className="btn primary wide" disabled={busy} onClick={() => onShare(p)}>{busy ? "사진 준비 중" : "이 사진 우리 반에 올리기"}</button>
      </div>
    </div>
  );
}

/* 아이 얼굴 등록 입구(#570). 팀 화면 FaceEnrollmentCard와 같은 조건·문구, 모양만 v2 줄 */
function FaceRow({ childId, name }: { childId: string; name: string }) {
  const consents = useConsents();
  const allowed = !!consents.data?.items.some((i) => i.item === "child_face" && i.agreed_at);
  const q = useQuery({ queryKey: ["face-enrollment", childId], enabled: allowed, queryFn: () => api<{ status: "none" | "processing" | "ready" | "failed" }>(`/api/v1/children/${childId}/face-enrollment`) });
  /* 12/24 등록 단추는 아직 등록 안 한 집에만. 등록한 집은 얼굴 등록 화면(더보기)에서 다시 등록·지우기 */
  if (!allowed || !q.data || q.data.status === "ready") return null;
  const st = q.data.status;
  return (
    <Link className="morerow" to={`/parent/children/${childId}/face-enrollment`}>
      <b>아이 얼굴 등록</b>
      <span>{st === "none" ? `등록하면 반 사진에서 ${nameI(name)}를 찾아 드려요` : st === "processing" ? "얼굴을 정리하고 있어요" : "등록 내역 · 다시 등록 · 지우기"}</span>
      {Ic.chev}
    </Link>
  );
}
