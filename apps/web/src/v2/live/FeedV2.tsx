import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useState } from "react";
import { OnState, LoadFail, LoadFailLine, Fail } from "./OnState";
import { Link } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useDeletePost, usePhotoUrl, usePosts, type Post } from "@/api/feed";
import { useSession } from "@/app/session";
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
type Cm = { id: string; body: string; author_label: string; created_at: string; can_delete: boolean };

const ago = (iso: string) => {
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return "방금"; if (m < 60) return `${m}분 전`; if (m < 24 * 60) return `${Math.round(m / 60)}시간 전`; if (m < 48 * 60) return "어제";
  const d = new Date(iso); return `${d.getMonth() + 1}월 ${d.getDate()}일`;
};

function Slide({ url, onClick }: { url: string; onClick: () => void }) {
  const u = usePhotoUrl(url);
  return (
    <button type="button" onClick={onClick} aria-label="사진 크게 보기" style={{ flex: "0 0 100%", height: 300, display: "grid", placeItems: "center", scrollSnapAlign: "start", background: "var(--card)" }}>
      {u.data ? <img src={u.data} alt="" style={{ maxWidth: "100%", maxHeight: 300, width: "auto", height: "auto", borderRadius: 12, display: "block" }} /> : <span aria-busy style={{ width: "100%", height: 300 }} />}
    </button>
  );
}

function PostCard({ p, me, myName, onView, onComments }: { p: PV; me: string; myName: string; onView: (i: number) => void; onComments: () => void }) {
  const qc = useQueryClient();
  const del = useDeletePost();
  const [at, setAt] = useState(0);
  const [more, setMore] = useState(false);
  const [menu, setMenu] = useState(false);
  const [ask, setAsk] = useState(false);
  const like = useMutation({
    mutationFn: () => api(`/api/v1/posts/${p.id}/like`, { method: p.liked_by_me ? "DELETE" : "PUT" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["feed"] }),
  });
  const mine = p.author_id === me;
  const who = mine ? `${myName} 선생님` : "원 소식";
  const long = p.body.length > 60;
  return (
    <section className="card flush" style={{ gap: 0, overflow: "hidden" }}>
      <div className="row" style={{ gap: 10, padding: "14px 16px" }}>
        <span className="av" style={{ width: 36, height: 36, borderRadius: "50%", background: "var(--tint)", display: "grid", placeItems: "center", fontWeight: 700 }}>{who.slice(0, 1)}</span>
        <div className="f1"><p style={{ fontWeight: 700 }}>{who}</p><p className="cap">{ago(p.created_at)} · 원 전체</p></div>
        {mine && <button type="button" aria-label="글 메뉴" onClick={() => setMenu(!menu)} style={{ fontSize: 20, padding: "0 6px" }}>···</button>}
      </div>
      {menu && (
        <div style={{ padding: "0 16px 10px" }}>
          {ask ? (
            <div className="row" style={{ gap: 8 }}>
              <p className="cap f1">이 글을 지울까요? 보호자 화면에서도 사라져요.</p>
              <button type="button" className="btn gray sm" onClick={() => { setAsk(false); setMenu(false); }}>취소</button>
              <button type="button" className="btn sm" style={{ background: "var(--danger-fill)", color: "#fff" }} onClick={() => del.mutate(p.id)}>삭제</button>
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

function Comments({ postId, onClose }: { postId: string; onClose: () => void }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["feed", "comments", postId], queryFn: () => api<{ items: Cm[] }>(`/api/v1/posts/${postId}/comments?size=50`).then((r) => r.items) });
  const [text, setText] = useState("");
  const sc = useSheetDrag(onClose, !!text.trim());
  useSheetBack(true, () => { void sc.close(); }, true);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") void sc.close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [sc.close]);
  const add = useMutation({
    mutationFn: () => api(`/api/v1/posts/${postId}/comments`, { method: "POST", body: JSON.stringify({ body: text.trim() }) }),
    onSuccess: () => { setText(""); void qc.invalidateQueries({ queryKey: ["feed"] }); },
  });
  return (
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet" role="dialog" aria-label="댓글">
        {sc.grab}
        <p className="hl dp" style={{ fontSize: 19 }}>댓글 {list.data?.length ?? ""}</p>
        <div style={{ display: "flex", flexDirection: "column", gap: 12, maxHeight: 300, overflow: "auto" }}>
          {(list.data ?? []).map((c) => (
            <div key={c.id}><p style={{ fontSize: 13, fontWeight: 700 }}>{c.author_label} <span className="cap" style={{ fontWeight: 400 }}>{ago(c.created_at)}</span></p><p style={{ fontSize: 15, lineHeight: 1.5 }}>{c.body}</p></div>
          ))}
          {list.data?.length === 0 && <p className="cap">아직 댓글이 없어요.</p>}
        </div>
        <div className="row" style={{ gap: 8 }}>
          <input className="srch f1" style={{ height: 44, padding: "0 12px" }} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} placeholder="댓글 달기" aria-label="댓글 달기" />
          <button type="button" className="btn" disabled={!text.trim() || add.isPending} onClick={() => add.mutate()}>올리기</button>
        </div>
        {add.isError && <Fail>댓글을 올리지 못했어요. 쓴 글은 그대로 있어요. 다시 눌러 주세요.</Fail>}
        {list.isError && <LoadFailLine text="댓글을 불러오지 못했어요" onRetry={() => void list.refetch()} />}
      </div>
    </>
  );
}

export default function FeedV2() {
  const { user } = useSession();
  const cls = useClassId();
  const toast = useToast();
  const [write, setWrite] = useState(false);
  const posts = usePosts(user ? { kind: "org", id: user.org_id } : undefined);
  const [view, setView] = useState<{ post: PV; i: number } | null>(null);
  const [cm, setCm] = useState<string | null>(null);
  const list = (posts.data ?? []) as PV[];
  const myName = user?.display_name?.replace(/\s*선생님$/, "") ?? "";
  return (
    <>
      <header className="hd">
        <div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>원 소식</h1><p className="sub">원에서 학부모님께 올린 글이에요</p></div>
        <button type="button" className="btn sm" disabled={!user} onClick={() => setWrite(true)}>글쓰기</button>
      </header>
      <main className="main">
        {list.map((p) => <PostCard key={p.id} p={p} me={user?.id ?? ""} myName={myName} onView={(i) => setView({ post: p, i })} onComments={() => setCm(p.id)} />)}
        {posts.isError ? (
          <LoadFail title="원 소식을 불러오지 못했어요" onRetry={() => void posts.refetch()} />
        ) : !posts.isLoading && list.length === 0 && (
          <OnState title="아직 올라온 소식이 없어요" />
        )}
      </main>
      {write && user && <OrgCompose org={user.org_id} cls={cls} onClose={() => setWrite(false)} onDone={() => { setWrite(false); toast({ kind: "ok", title: "원 소식에 올렸어요" }); }} />}
      {cm && <Comments postId={cm} onClose={() => setCm(null)} />}
      {view && <PhotoViewer photos={view.post.photos} start={view.i} onClose={() => setView(null)} name={() => ""} caption={view.post.body} />}
    </>
  );
}
