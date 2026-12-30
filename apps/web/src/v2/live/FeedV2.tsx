import { fmtDate } from "@/domain/datetime";
import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useRef, useState } from "react";
import { OnState, LoadFail, Fail } from "./OnState";
import { Link, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { Comments as CommentList, NO_DRAFT } from "@/features/feed/Comments";
import { useDeletePost, usePhotoUrl, usePosts, type Post } from "@/api/feed";
import { useSession } from "@/app/session";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { useSheetBack } from "@/components/useSheetBack";
import { Back } from "./Icons";
import { useToast } from "@/components/Toast";
import { useClassId } from "./media";
import OrgCompose from "./OrgCompose";
import PhotoViewer from "./PhotoViewer";

/**
 * 원 소식(v2) · 캔버스 V2T11Feed 모양. 12/23 성주·태웅: 반 글은 보호자끼리만 보는 서버 규칙(lane_access)이라 선생님은 반 피드를 열 수 없어서, 원 소식(organizations/{org}/posts)을 보여 준다. 12/29 성주: 글쓰기는 모아 둔 사진을 골라 올린다(OrgCompose).
 * 12/21 성주: 이웃 공유는 이번에 뺀다.
 * API: GET classrooms/{id}/posts(PostView: like_count·liked_by_me·comment_count), PUT/DELETE posts/{id}/like, GET/POST posts/{id}/comments, DELETE posts/{id}.
 * 글쓴이는 author_id만 와서 내 글이면 내 이름, 아니면 학부모 화면처럼 '원 소식'. 숨기기는 원장·원 칸 글만이라 선생님 화면에는 없다.
 */
type PV = Post & { like_count: number; liked_by_me: boolean; comment_count: number };

const inTown = (p?: PV) => SHOW_OPTIONAL_FEATURES && !!p?.share_neighborhood;

const ago = (iso: string) => {
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return "방금"; if (m < 60) return `${m}분 전`; if (m < 24 * 60) return `${Math.round(m / 60)}시간 전`; if (m < 48 * 60) return "어제";
  return fmtDate(iso);
};

function Slide({ url, onClick }: { url: string; onClick: () => void }) {
  const u = usePhotoUrl(url);
  return (
    <button type="button" onClick={onClick} aria-label="사진 크게 보기" style={{ flex: "0 0 100%", height: 300, display: "grid", placeItems: "center", scrollSnapAlign: "start", background: "var(--card)" }}>
      {u.data ? <img src={u.data} alt="" style={{ maxWidth: "100%", maxHeight: 300, width: "auto", height: "auto", borderRadius: 12, display: "block" }} /> : <span aria-busy style={{ width: "100%", height: 300 }} />}
    </button>
  );
}

function PostCard({ p, me, myName, focused, onDeleted, onView, onComments }: { p: PV; me: string; myName: string; focused?: boolean; onDeleted?: () => void; onView: (i: number) => void; onComments: () => void }) {
  const qc = useQueryClient();
  const del = useDeletePost();
  const [at, setAt] = useState(0);
  const [more, setMore] = useState(false);
  const mine = p.author_id === me;
  const [menu, setMenu] = useState(Boolean(focused && mine));
  const autoOpened = useRef(Boolean(focused && mine));
  const [ask, setAsk] = useState(false);
  const cardRef = useRef<HTMLElement>(null);
  const like = useMutation({
    mutationFn: () => api(`/api/v1/posts/${p.id}/like`, { method: p.liked_by_me ? "DELETE" : "PUT" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["feed"] }),
  });
  useEffect(() => {
    if (focused) cardRef.current?.scrollIntoView({ block: "center" });
  }, [focused]);
  useEffect(() => {
    if (focused && mine && !autoOpened.current) {
      autoOpened.current = true;
      setMenu(true);
    }
  }, [focused, mine]);
  const who = mine ? `${myName} 선생님` : "원 소식";
  const long = p.body.length > 60;
  return (
    <section ref={cardRef} id={`post-${p.id}`} className="card flush" style={{ gap: 0, overflow: "hidden", boxShadow: focused ? "inset 0 0 0 2px var(--blue)" : undefined }}>
      {focused && <p className="cap" style={{ padding: "10px 16px 0", color: "var(--blue-ink)", fontWeight: 700 }}>바꾼 사진이 들어 있는 글이에요. {mine ? "필요하면 아래에서 지워 주세요." : "다른 분이 올려서 직접 지울 수는 없어요."}</p>}
      <div className="row" style={{ gap: 10, padding: "14px 16px" }}>
        <span className="av" style={{ width: 36, height: 36, borderRadius: "50%", background: "var(--tint)", display: "grid", placeItems: "center", fontWeight: 700 }}>{who.slice(0, 1)}</span>
        <div className="f1"><p style={{ fontWeight: 700 }}>{who}</p><p className="cap">{ago(p.created_at)} · {inTown(p) ? "원 전체와 동네" : "원 전체"}</p></div>
        {mine && <button type="button" aria-label="글 메뉴" onClick={() => setMenu(!menu)} style={{ fontSize: 20, padding: "0 6px" }}>···</button>}
      </div>
      {menu && (
        <div style={{ padding: "0 16px 10px" }}>
          {ask ? (
            <div className="row" style={{ gap: 8 }}>
              <p className="cap f1">이 글을 지울까요? 보호자 화면에서도 사라져요.</p>
              <button type="button" className="btn gray sm" onClick={() => { setAsk(false); setMenu(false); }}>취소</button>
              <button type="button" className="btn sm" style={{ background: "var(--danger-fill)", color: "#fff" }} onClick={() => del.mutate(p.id, { onSuccess: () => onDeleted?.() })}>삭제</button>
            </div>
          ) : <button type="button" className="btn gray sm" onClick={() => setAsk(true)}>글 삭제</button>}
          {del.isError && <Fail>글을 지우지 못했어요. 다시 눌러 주세요.</Fail>}
        </div>
      )}
      {p.photos.length > 0 && (
        <div style={{ position: "relative" }}>
          <div style={{ display: "flex", overflowX: "auto", scrollSnapType: "x mandatory", scrollbarWidth: "none" }} onScroll={(e) => setAt(Math.round(e.currentTarget.scrollLeft / e.currentTarget.clientWidth))}>
            {p.photos.map((ph, i) => <Slide key={ph.id} url={ph.file_url} onClick={() => onView(i)} />)}
          </div>
          {p.photos.length > 1 && <span className="num" style={{ position: "absolute", right: 12, top: 10, fontSize: 12, fontWeight: 700, color: "#fff", background: "rgba(0,0,0,.62)", padding: "2px 8px", borderRadius: 8 }}>{at + 1}/{p.photos.length}</span>}
        </div>
      )}
      <div style={{ padding: "10px 16px 14px", display: "flex", flexDirection: "column", gap: 6 }}>
        <div className="row" style={{ gap: 14 }}>
          <button type="button" aria-pressed={p.liked_by_me} aria-label="좋아요" onClick={() => like.mutate()} style={{ fontSize: 22, color: p.liked_by_me ? "#E5484D" : "var(--ink)" }}>{p.liked_by_me ? "♥" : "♡"}</button>
          <button type="button" aria-label="댓글" onClick={onComments} style={{ fontSize: 15, fontWeight: 600 }}>댓글</button>
          {p.photos.length > 1 && <span className="row f1" style={{ justifyContent: "center", gap: 4 }}>{p.photos.map((ph, i) => <i key={ph.id} style={{ width: 6, height: 6, borderRadius: 3, background: i === at ? "var(--blue-fill)" : "var(--fill2)" }} />)}</span>}
        </div>
        {p.like_count > 0 && <p style={{ fontWeight: 700, fontSize: 14 }}>좋아요 {p.like_count}개</p>}
        <p style={{ fontSize: 15, lineHeight: 1.5 }}><b>{who}</b> {long && !more ? <>{p.body.slice(0, 60)}… <button type="button" className="cap" onClick={() => setMore(true)}>더 보기</button></> : p.body}</p>
        {p.comment_count > 0 && <button type="button" className="cap" style={{ alignSelf: "flex-start" }} onClick={onComments}>댓글 {p.comment_count}개 모두 보기</button>}
      </div>
    </section>
  );
}

function Comments({ postId, post, onClose }: { postId: string; post?: PV; onClose: () => void }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState(NO_DRAFT);
  const sc = useSheetDrag(onClose, !!draft.text.trim());
  useSheetBack(true, () => { void sc.close(); }, true);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") void sc.close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [sc.close]);
  return (
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet cmt-sheet" role="dialog" aria-label="댓글">
        {sc.grab}
        <p className="hl dp" style={{ fontSize: 19 }}>댓글 {post?.comment_count || ""}</p>
        <CommentList postId={postId} town={inTown(post)} draft={draft} setDraft={setDraft} onChange={() => void qc.invalidateQueries({ queryKey: ["feed", "posts"] })} />
      </div>
    </>
  );
}

export default function FeedV2() {
  const { user } = useSession();
  const cls = useClassId();
  const qc = useQueryClient();
  const toast = useToast();
  const [sp, setSp] = useSearchParams();
  const [write, setWrite] = useState(false);
  const posts = usePosts(user ? { kind: "org", id: user.org_id } : undefined);
  const [view, setView] = useState<{ post: PV; i: number } | null>(null);
  const [cm, setCm] = useState(sp.get("post")); /* 댓글 알림을 누르면 그 글의 댓글이 열린다 */
  const focusId = sp.get("focus");
  const baseList = (posts.data ?? []) as PV[];
  const needFocused = Boolean(focusId && !posts.isLoading && !baseList.some((p) => p.id === focusId));
  const focusedPost = useQuery({
    queryKey: ["feed", "post", focusId],
    enabled: needFocused,
    retry: (count, error) => !(error instanceof ApiError && [403, 404].includes(error.status)) && count < 2,
    queryFn: () => api<{ post: PV }>(`/api/v1/posts/${encodeURIComponent(focusId!)}`).then((r) => r.post),
  });
  const focusedData = !focusedPost.isError ? focusedPost.data : undefined;
  const list = focusedData && !baseList.some((p) => p.id === focusedData.id) ? [focusedData, ...baseList] : baseList;
  const onPostDeleted = (postId: string) => {
    qc.removeQueries({ queryKey: ["feed", "post", postId] });
    if (focusId === postId) {
      setSp((prev) => { const next = new URLSearchParams(prev); next.delete("focus"); return next; }, { replace: true });
    }
  };
  const myName = user?.display_name?.replace(/\s*선생님$/, "") ?? "";
  return (
    <>
      <header className="hd">
        <div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>원 소식</h1><p className="sub">원에서 학부모님께 올린 글이에요</p></div>
        <button type="button" className="btn sm" disabled={!user} onClick={() => setWrite(true)}>글쓰기</button>
      </header>
      <main className="main">
        {list.map((p) => <PostCard key={p.id} p={p} me={user?.id ?? ""} myName={myName} focused={p.id === focusId} onDeleted={() => onPostDeleted(p.id)} onView={(i) => setView({ post: p, i })} onComments={() => setCm(p.id)} />)}
        {posts.isError ? (
          <LoadFail title="원 소식을 불러오지 못했어요" onRetry={() => void posts.refetch()} />
        ) : !posts.isLoading && list.length === 0 && (
          <OnState title="아직 올라온 소식이 없어요" />
        )}
      </main>
      {write && user && <OrgCompose org={user.org_id} cls={cls} onClose={() => setWrite(false)} onDone={() => { setWrite(false); toast({ kind: "ok", title: "원 소식에 올렸어요" }); }} />}
      {cm && <Comments postId={cm} post={list.find((p) => p.id === cm)} onClose={() => setCm(null)} />}
      {view && <PhotoViewer photos={view.post.photos} start={view.i} onClose={() => setView(null)} name={() => ""} caption={view.post.body} />}
    </>
  );
}
