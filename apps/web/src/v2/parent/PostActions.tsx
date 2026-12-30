/* 우리 반 글의 좋아요·댓글(12/24 #740). 글 좋아요는 PUT·DELETE posts/{id}/like, 댓글 목록은 세 화면이 같이 쓰는 Comments */
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { Comments, NO_DRAFT, type Draft } from "@/features/feed/Comments";

type Engagement = { like_count: number; liked_by_me: boolean; comment_count: number };

const drafts = new Map<string, Draft>();

export function PostActions({ postId, town, like, liked, comment, start = false }: { postId: string; town?: boolean; like: number; liked: boolean; comment: number; start?: boolean }) {
  const qc = useQueryClient();
  /* 형제 반을 오가도 쓰던 댓글이 남게 글마다 적어 둔다(다른 계정에는 보이지 않게 계정별로) */
  const { user } = useSession();
  const slot = `${user?.id}|${postId}`;
  const [open, setOpen] = useState(() => start || drafts.has(slot));
  const [draft, setText] = useState(() => drafts.get(slot) ?? NO_DRAFT);
  const setDraft = (d: Draft) => { if (d.text || d.to) drafts.set(slot, d); else drafts.delete(slot); setText(d); };
  const url = `/api/v1/posts/${encodeURIComponent(postId)}`;
  const apply = (e: Partial<Engagement>) => (["posts", "post"]).forEach((kind) => qc.setQueriesData<{ id: string }[]>({ queryKey: ["feed", kind] }, (ps) => ps?.map((p) => (p.id === postId ? { ...p, ...e } : p))));
  /* 누르자마자 바뀌고, 저장에 실패하면 되돌린다 */
  const heart = useMutation({
    mutationFn: (on: boolean) => api<Engagement>(`${url}/like`, { method: on ? "PUT" : "DELETE" }),
    onMutate: (on) => { apply({ liked_by_me: on, like_count: Math.max(0, like + (on ? 1 : -1)) }); return { liked_by_me: liked, like_count: like }; },
    onError: (_e, _on, before) => { if (before) apply(before); },
    onSuccess: apply,
  });
  const again = () => { void qc.invalidateQueries({ queryKey: ["feed", "posts"] }); void qc.invalidateQueries({ queryKey: ["feed", "post"] }); };
  return (
    <div className="pact">
      <div className="pact-row">
        <button type="button" className={`pact-b${liked ? " on" : ""}`} aria-pressed={liked} aria-label={`좋아요 ${like}개`} disabled={heart.isPending} onClick={() => heart.mutate(!liked)}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill={liked ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" /></svg>{like > 0 && like}
        </button>
        <button type="button" className="pact-b" aria-expanded={open} aria-label={`댓글 ${comment}개`} onClick={() => setOpen(!open)}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 5h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-4 3V6" /></svg>{comment > 0 && comment}
        </button>
      </div>
      {heart.isError && <p className="err" role="alert">좋아요를 저장하지 못했어요. 다시 눌러 주세요.</p>}
      {open && <div className="pact-c"><Comments postId={postId} town={town} persisted draft={draft} setDraft={setDraft} onChange={again} /></div>}
    </div>
  );
}
