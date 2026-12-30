import { fmtDate } from "@/domain/datetime";
import { useEffect, useState } from "react";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import type { Photo, Post } from "@/api/feed";
import { useSheetBack } from "@/components/useSheetBack";

/** 사진 1장은 크게, 2장은 나란히, 3장 이상은 네 칸(넘치면 +N) */
export function PhotoGrid({ photos, onOpen }: { photos: Photo[]; onOpen: (index: number) => void }) {
  if (!photos.length) return null;
  const shown = photos.slice(0, 4);
  const cols = photos.length === 1 ? "grid-cols-1" : "grid-cols-2";
  return (
    <div className={`grid gap-1 overflow-hidden rounded-md ${cols}`}>
      {shown.map((p, i) => (
        <button key={p.id} type="button" onClick={() => onOpen(i)} aria-label={`사진 ${i + 1}장 크게 보기`} className="relative block overflow-hidden active:opacity-80">
          <AuthPhoto photo={p} className={`w-full ${photos.length === 1 ? "aspect-[4/3]" : "aspect-square"}`} />
          {i === 3 && photos.length > 4 && <span className="absolute inset-0 grid place-items-center bg-ink/55 text-headline font-bold text-card">+{photos.length - 4}</span>}
        </button>
      ))}
    </div>
  );
}

/** 사진 크게 보기. 좌우 버튼과 닫기 버튼, Esc 키 */
export function PhotoViewer({ photos, index, onIndex, onClose }: { photos: Photo[]; index: number; onIndex: (i: number) => void; onClose: () => void }) {
  useSheetBack(true, onClose);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft" && index > 0) onIndex(index - 1);
      if (e.key === "ArrowRight" && index < photos.length - 1) onIndex(index + 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, photos.length, onIndex, onClose]);
  const p = photos[index];
  if (!p) return null;
  const btn = "grid size-11 place-items-center rounded-full bg-card/90 text-ink active:scale-95";
  return (
    <div role="dialog" aria-modal="true" aria-label="사진 크게 보기" className="fixed inset-0 z-[70] grid grid-rows-[auto_1fr_auto] bg-ink">
      <div className="flex items-center justify-between px-3 pt-[max(12px,env(safe-area-inset-top))]">
        <span className="px-2 text-callout font-semibold tabular-nums text-card">{index + 1} / {photos.length}</span>
        <button type="button" onClick={onClose} aria-label="닫기" className={btn}>
          <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden><path d="M6 6l12 12M18 6L6 18" /></svg>
        </button>
      </div>
      <div className="grid place-items-center overflow-hidden p-3">
        <AuthPhoto photo={p} fit="contain" className="max-h-full w-full max-w-[640px] rounded-md" />
      </div>
      <div className="flex items-center justify-center gap-4 pb-[max(16px,env(safe-area-inset-bottom))]">
        <button type="button" disabled={index === 0} onClick={() => onIndex(index - 1)} aria-label="이전 사진" className={`${btn} disabled:opacity-30`}><Icon name="chevL" className="size-5" /></button>
        <button type="button" disabled={index === photos.length - 1} onClick={() => onIndex(index + 1)} aria-label="다음 사진" className={`${btn} disabled:opacity-30`}><Icon name="chevR" className="size-5" /></button>
      </div>
    </div>
  );
}

/** 몇 분 전·몇 시간 전, 하루가 지나면 날짜 */
function ago(iso: string) {
  const m = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (m < 1) return "방금 전";
  if (m < 60) return `${m}분 전`;
  if (m < 60 * 24) return `${Math.round(m / 60)}시간 전`;
  return fmtDate(iso);
}

/** 사진 슬라이드: 옆으로 밀어 넘기고 오른쪽 위에 몇 번째인지 보여 준다. 누르면 크게 본다 */
export function PhotoCarousel({ photos, onOpen }: { photos: Photo[]; onOpen: (index: number) => void }) {
  const [at, setAt] = useState(0);
  /* 칸 비율은 첫 사진을 따르되 세로 4:5, 가로 1.91:1을 넘지 않게 한다(얼굴이 너무 잘리지 않도록) */
  const [ratio, setRatio] = useState(4 / 5);
  if (!photos.length) return null;
  return (
    <div className="relative">
      <ul
        className="flex snap-x snap-mandatory overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        onScroll={(e) => setAt(Math.round(e.currentTarget.scrollLeft / e.currentTarget.clientWidth))}
        aria-label="사진"
      >
        {photos.map((p, i) => (
          <li key={p.id} className="w-full shrink-0 snap-center" style={{ aspectRatio: ratio }}>
            <button type="button" onClick={() => onOpen(i)} aria-label={`사진 ${i + 1}장 크게 보기`} className="block size-full active:opacity-90">
              <AuthPhoto photo={p} className="size-full" onSize={i === 0 ? (w, h) => setRatio(Math.min(1.91, Math.max(4 / 5, w / h))) : undefined} />
            </button>
          </li>
        ))}
      </ul>
      {photos.length > 1 && <span aria-hidden className="pointer-events-none absolute right-3 top-3 rounded-full bg-ink/60 px-2 py-0.5 text-caption font-semibold tabular-nums text-card">{at + 1}/{photos.length}</span>}
    </div>
  );
}

/** 글 카드. 작성자 이름은 API에 없어서 '나' 또는 칸 이름으로 보여 준다. 더보기(⋯)는 지우기·숨기기처럼 할 수 있는 일이 있을 때만 나온다 */
export function PostCard({ post, mine, onOpenPhoto, action }: { post: Post; mine: boolean; onOpenPhoto: (i: number) => void; action?: { label: string; run: () => void } }) {
  const who = mine ? "나" : post.author_label || (post.lane === "class" ? "우리 반 보호자" : "원 소식");
  return (
    <article className="overflow-hidden rounded-lg bg-card shadow-card">
      <header className="flex items-center gap-3 px-3 py-2.5">
        <span aria-hidden className={`grid size-10 shrink-0 place-items-center rounded-full text-callout font-bold ${mine ? "bg-tint text-accent-ink" : "bg-fill text-ink"}`}>{who.slice(0, 1)}</span>
        <span className="min-w-0 flex-1">
          <b className="block truncate text-callout">{who}</b>
          <time className="text-caption text-ink2">{ago(post.created_at)}</time>
        </span>
        {action && (
          <button type="button" onClick={action.run} aria-label={action.label} className="grid size-11 place-items-center rounded-full text-ink2 active:scale-95">
            <svg viewBox="0 0 24 24" className="size-5" fill="currentColor" aria-hidden><circle cx="5" cy="12" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="19" cy="12" r="1.8" /></svg>
          </button>
        )}
      </header>
      <PhotoCarousel photos={post.photos} onOpen={onOpenPhoto} />
      <PostEngagement post={post} who={who} />
    </article>
  );
}

type Engagement = Pick<Post, "like_count" | "liked_by_me" | "comment_count">;
type FeedComment = { id: string; body: string; author_label: string; created_at: string; can_delete: boolean };

function PostEngagement({ post, who }: { post: Post; who: string }) {
  const queryClient = useQueryClient();
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [body, setBody] = useState("");
  const commentsKey = ["feed", "comments-paged", post.id];
  const comments = useInfiniteQuery({
    queryKey: commentsKey,
    queryFn: ({ pageParam }) => api<{ items: FeedComment[]; total: number; page: number; size: number }>(`/api/v1/posts/${encodeURIComponent(post.id)}/comments?page=${pageParam}&size=20`),
    initialPageParam: 1,
    getNextPageParam: (lastPage) => lastPage.page * lastPage.size < lastPage.total ? lastPage.page + 1 : undefined,
    enabled: commentsOpen,
  });
  const visibleComments = comments.data?.pages.flatMap((page) => page.items) ?? [];
  const updateEngagement = (engagement: Engagement) => {
    queryClient.setQueriesData<Post[]>({ queryKey: ["feed", "posts"] }, (items) =>
      items?.map((item) => item.id === post.id ? { ...item, ...engagement } : item));
    void queryClient.invalidateQueries({ queryKey: ["feed", "neighborhood"] });
  };
  const like = useMutation({
    mutationFn: () => api<Engagement>(`/api/v1/posts/${encodeURIComponent(post.id)}/like`, { method: post.liked_by_me ? "DELETE" : "PUT" }),
    onSuccess: updateEngagement,
  });
  const refreshComments = () => {
    void queryClient.invalidateQueries({ queryKey: commentsKey });
    void queryClient.invalidateQueries({ queryKey: ["feed", "posts"] });
  };
  const comment = useMutation({
    mutationFn: (text: string) => api<{ comment: FeedComment }>(`/api/v1/posts/${encodeURIComponent(post.id)}/comments`, {
      method: "POST", body: JSON.stringify({ body: text }),
    }),
    onSuccess: () => { setBody(""); refreshComments(); },
  });
  const removeComment = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/comments/${encodeURIComponent(id)}`, { method: "DELETE" }),
    onSuccess: refreshComments,
  });

  return <div className="px-3 pb-3">
    <div className="flex items-center gap-1 pt-1" aria-label="글 반응">
      <button type="button" aria-label={post.liked_by_me ? "좋아요 취소" : "좋아요"} aria-pressed={post.liked_by_me} disabled={like.isPending}
        onClick={() => like.mutate()} className={`grid size-11 place-items-center rounded-full active:scale-95 disabled:opacity-50 ${post.liked_by_me ? "text-danger" : "text-ink"}`}>
        <svg viewBox="0 0 24 24" className="size-6" fill={post.liked_by_me ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20.5 8.3c0 4.5-8.5 10.8-8.5 10.8S3.5 12.8 3.5 8.3a4.3 4.3 0 0 1 8.5-.7 4.3 4.3 0 0 1 8.5.7Z" /></svg>
      </button>
      <button type="button" aria-label="댓글 보기" aria-expanded={commentsOpen} onClick={() => setCommentsOpen(!commentsOpen)} className="grid size-11 place-items-center rounded-full text-ink active:scale-95">
        <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 11.5a8 8 0 0 1-8 8 8.5 8.5 0 0 1-3.3-.7L4 20l1.2-4.3A8 8 0 1 1 20 11.5Z" /></svg>
      </button>
    </div>
    <p className="text-footnote font-semibold text-ink">좋아요 {post.like_count ?? 0}개</p>
    <p className="mt-1 whitespace-pre-line break-keep text-body text-ink"><b className="mr-1.5 text-callout font-semibold">{who}</b>{post.body}</p>
    <button type="button" onClick={() => setCommentsOpen(!commentsOpen)} aria-expanded={commentsOpen} className="mt-1 min-h-8 text-left text-footnote text-ink2">
      {post.comment_count ? `댓글 ${post.comment_count}개 모두 보기` : "댓글 달기"}
    </button>
    {like.isError && <p role="alert" className="text-footnote text-danger">좋아요를 저장하지 못했어요.</p>}
    {commentsOpen && <div className="mt-2 grid gap-3 border-t border-sep pt-3 text-footnote">
      <QueryState queries={[comments]} skeleton={1} errorTitle="댓글을 불러오지 못했어요">
        {comments.data && (visibleComments.length ? <ul className="grid gap-3">
          {visibleComments.map((item) => <li key={item.id} className="flex items-start gap-2">
            <p className="min-w-0 flex-1 whitespace-pre-line break-keep"><b className="mr-1.5 font-semibold">{item.author_label}</b>{item.body}</p>
            {item.can_delete && <button type="button" disabled={removeComment.isPending} onClick={() => removeComment.mutate(item.id)} className="min-h-8 shrink-0 text-ink2 underline underline-offset-2">삭제</button>}
          </li>)}
        </ul> : <p className="text-ink2">아직 댓글이 없어요.</p>)}
      </QueryState>
      {comments.hasNextPage && <button type="button" disabled={comments.isFetchingNextPage} onClick={() => void comments.fetchNextPage()} className="min-h-9 text-left font-semibold text-accent-ink disabled:opacity-40">{comments.isFetchingNextPage ? "댓글 불러오는 중" : "댓글 더 보기"}</button>}
      <form onSubmit={(event) => { event.preventDefault(); if (body.trim()) comment.mutate(body.trim()); }} className="flex items-center gap-2">
        <input aria-label="댓글" required maxLength={1000} value={body} onChange={(event) => setBody(event.target.value)} placeholder="댓글 달기" className="h-11 min-w-0 flex-1 rounded-md border border-line bg-card px-3 text-footnote text-ink" />
        <button type="submit" disabled={comment.isPending || !body.trim()} className="min-h-11 shrink-0 px-2 font-semibold text-accent-ink disabled:opacity-40">게시</button>
      </form>
      {comment.isError && <p role="alert" className="text-danger">댓글을 등록하지 못했어요. 다시 시도해 주세요.</p>}
      {removeComment.isError && <p role="alert" className="text-danger">댓글을 삭제하지 못했어요. 다시 시도해 주세요.</p>}
    </div>}
  </div>;
}
