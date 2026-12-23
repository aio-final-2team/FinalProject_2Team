import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { Photo } from "@/api/feed";
import { Button } from "@/components/Button";
import { QueryState } from "@/components/QueryState";
import { PhotoCarousel } from "./parts";

type NeighborhoodPost = {
  id: string;
  body: string;
  author_label: string;
  created_at: string;
  photos: Photo[];
  like_count: number;
  liked_by_me: boolean;
  comment_count: number;
};
type Page = { items: NeighborhoodPost[]; total: number; page: number; size: number };
type Engagement = Pick<NeighborhoodPost, "like_count" | "liked_by_me" | "comment_count">;
type Comment = { id: string; post_id: string; body: string; author_label: string; created_at: string; can_delete: boolean };

export function NeighborhoodFeed({ onOpenPhoto }: { onOpenPhoto: (photos: Photo[], index: number) => void }) {
  const [page, setPage] = useState(1);
  const feed = useQuery({
    queryKey: ["feed", "neighborhood", page],
    queryFn: () => api<Page>(`/api/v1/feed/neighborhood?page=${page}&size=20`),
  });

  return <section aria-label="동네 소식" className="grid gap-3">
    <p className="rounded-lg bg-card p-3 text-footnote text-ink2 shadow-card">같은 지역의 다른 원 학부모가 동네에 공유한 글이에요.</p>
    <QueryState queries={[feed]} skeleton={3} errorTitle="동네 소식을 불러오지 못했어요">
      {feed.data && (feed.data.items.length ? <>
        {feed.data.items.map(post => <article key={post.id} className="overflow-hidden rounded-lg bg-card shadow-card">
          <header className="px-3 py-2.5">
            <b className="block text-callout">{post.author_label}</b>
            <time dateTime={post.created_at} className="text-caption text-ink2">{new Date(post.created_at).toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric" })}</time>
          </header>
          <PhotoCarousel photos={post.photos} onOpen={index => onOpenPhoto(post.photos, index)} />
          <p className="whitespace-pre-line break-keep px-3 py-3 text-body">{post.body}</p>
          <NeighborhoodActions post={post} page={page} />
        </article>)}
        {feed.data.total > 20 && <div className="flex items-center justify-center gap-3">
          <Button type="button" size="sm" variant="gray" disabled={page === 1} onClick={() => setPage(page - 1)}>이전</Button>
          <span className="text-footnote text-ink2">{page} / {Math.ceil(feed.data.total / 20)}</span>
          <Button type="button" size="sm" variant="gray" disabled={page * 20 >= feed.data.total} onClick={() => setPage(page + 1)}>다음</Button>
        </div>}
      </> : <p className="rounded-lg bg-card p-4 text-footnote text-ink2 shadow-card">아직 동네에 공유된 글이 없어요.</p>)}
    </QueryState>
  </section>;
}

export function NeighborhoodActions({ post, page }: { post: NeighborhoodPost; page: number }) {
  const queryClient = useQueryClient();
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [body, setBody] = useState("");
  const pageKey = ["feed", "neighborhood", page];
  const commentKey = ["feed", "comments", post.id];
  const comments = useQuery({
    queryKey: commentKey,
    queryFn: () => api<{ items: Comment[] }>(`/api/v1/posts/${encodeURIComponent(post.id)}/comments?size=100`),
    enabled: commentsOpen,
  });
  const applyEngagement = (engagement: Engagement) => queryClient.setQueryData<Page>(pageKey, current => current && ({
    ...current, items: current.items.map(item => item.id === post.id ? { ...item, ...engagement } : item),
  }));
  const like = useMutation({
    mutationFn: () => api<Engagement>(`/api/v1/posts/${encodeURIComponent(post.id)}/like`, { method: post.liked_by_me ? "DELETE" : "PUT" }),
    onSuccess: applyEngagement,
  });
  const comment = useMutation({
    mutationFn: (text: string) => api<{ comment: Comment }>(`/api/v1/posts/${encodeURIComponent(post.id)}/comments`, {
      method: "POST", body: JSON.stringify({ body: text }),
    }),
    onSuccess: () => { setBody(""); queryClient.invalidateQueries({ queryKey: commentKey }); queryClient.invalidateQueries({ queryKey: pageKey }); },
  });
  const removeComment = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/comments/${encodeURIComponent(id)}`, { method: "DELETE" }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: commentKey }); queryClient.invalidateQueries({ queryKey: pageKey }); },
  });

  return <div className="border-t border-line px-3 py-2.5 text-footnote">
    <div className="flex gap-2">
      <Button type="button" size="sm" variant={post.liked_by_me ? "tinted" : "gray"} loading={like.isPending} onClick={() => like.mutate()}>
        좋아요 {post.like_count}
      </Button>
      <Button type="button" size="sm" variant="gray" onClick={() => setCommentsOpen(!commentsOpen)}>
        댓글 {post.comment_count}
      </Button>
    </div>
    {like.isError && <p role="alert" className="mt-2 text-danger">좋아요를 저장하지 못했어요.</p>}
    {commentsOpen && <div className="mt-3 grid gap-3">
      <QueryState queries={[comments]} skeleton={1} errorTitle="댓글을 불러오지 못했어요">
        {comments.data && (comments.data.items.length ? <ul className="grid gap-2">
          {comments.data.items.map(item => <li key={item.id} className="rounded-md bg-fill p-2">
            <div className="flex items-start justify-between gap-2"><b>{item.author_label}</b>
              {item.can_delete && <button type="button" disabled={removeComment.isPending} className="text-accent" onClick={() => removeComment.mutate(item.id)}>삭제</button>}
            </div>
            <p className="mt-1 whitespace-pre-line break-keep">{item.body}</p>
          </li>)}
        </ul> : <p className="text-ink2">아직 댓글이 없어요.</p>)}
      </QueryState>
      <form onSubmit={event => { event.preventDefault(); if (body.trim()) comment.mutate(body.trim()); }} className="flex gap-2">
        <input aria-label="댓글" required maxLength={1000} value={body} onChange={event => setBody(event.target.value)} placeholder="댓글 쓰기" className="h-10 min-w-0 flex-1 rounded-sm border border-line bg-card px-3 text-ink" />
        <Button type="submit" size="sm" loading={comment.isPending}>등록</Button>
      </form>
      {comment.isError && <p role="alert" className="text-danger">댓글을 등록하지 못했어요. 다시 시도해 주세요.</p>}
      {removeComment.isError && <p role="alert" className="text-danger">댓글을 삭제하지 못했어요. 다시 시도해 주세요.</p>}
    </div>}
  </div>;
}
