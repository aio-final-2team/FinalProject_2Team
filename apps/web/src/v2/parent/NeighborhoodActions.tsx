import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { Photo } from "@/api/feed";
import { Button } from "@/components/Button";
import { Comments, NO_DRAFT } from "@/features/feed/Comments";

export type NeighborhoodPost = {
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

export function NeighborhoodActions({ post, page, start = false }: { post: NeighborhoodPost; page: number; start?: boolean }) {
  const queryClient = useQueryClient();
  const [commentsOpen, setCommentsOpen] = useState(start);
  const [draft, setDraft] = useState(NO_DRAFT);
  const pageKey = ["feed", "neighborhood", page];
  const applyEngagement = (engagement: Engagement) => queryClient.setQueryData<Page>(pageKey, current => current && ({
    ...current, items: current.items.map(item => item.id === post.id ? { ...item, ...engagement } : item),
  }));
  const like = useMutation({
    mutationFn: () => api<Engagement>(`/api/v1/posts/${encodeURIComponent(post.id)}/like`, { method: post.liked_by_me ? "DELETE" : "PUT" }),
    onSuccess: applyEngagement,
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
    {commentsOpen && <div className="mt-3"><Comments postId={post.id} draft={draft} setDraft={setDraft} onChange={() => void queryClient.invalidateQueries({ queryKey: pageKey })} /></div>}
  </div>;
}
