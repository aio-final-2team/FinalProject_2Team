/* 우리 반·원 소식 글의 좋아요·댓글. 서버의 posts/{id}/like·comments API를 함께 쓴다. */
import { useState, type FormEvent, type ReactNode } from "react";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { when } from "./data";

type Engagement = { like_count: number; liked_by_me: boolean; comment_count: number };
type Comment = { id: string; body: string; author_label: string; created_at: string; can_delete: boolean };

const drafts = new Map<string, string>();

export function PostActions({ postId, like, liked, comment, caption }: { postId: string; like: number; liked: boolean; comment: number; caption: ReactNode }) {
  const qc = useQueryClient();
  /* 형제 반을 오가도 쓰던 댓글이 남게 글마다 적어 둔다(다른 계정에는 보이지 않게 계정별로) */
  const { user } = useSession();
  const slot = `${user?.id}|${postId}`;
  const [open, setOpen] = useState(() => drafts.has(slot));
  const [text, setDraft] = useState(() => drafts.get(slot) ?? "");
  const setText = (t: string) => { if (t) drafts.set(slot, t); else drafts.delete(slot); setDraft(t); };
  const key = ["feed", "comments-paged", postId];
  const url = `/api/v1/posts/${encodeURIComponent(postId)}`;
  const apply = (e: Partial<Engagement>) => {
    for (const queryKey of [["feed", "posts"], ["feed", "post"]])
      qc.setQueriesData<{ id: string }[]>({ queryKey }, (ps) => ps?.map((p) => (p.id === postId ? { ...p, ...e } : p)));
  };
  const list = useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam }) => api<{ items: Comment[]; total: number; page: number; size: number }>(`${url}/comments?page=${pageParam}&size=20`),
    initialPageParam: 1,
    getNextPageParam: (last) => last.page * last.size < last.total ? last.page + 1 : undefined,
    enabled: open,
  });
  const comments = list.data?.pages.flatMap((page) => page.items) ?? [];
  /* 누르자마자 바뀌고, 저장에 실패하면 되돌린다 */
  const heart = useMutation({
    mutationFn: (on: boolean) => api<Engagement>(`${url}/like`, { method: on ? "PUT" : "DELETE" }),
    onMutate: (on) => { apply({ liked_by_me: on, like_count: Math.max(0, like + (on ? 1 : -1)) }); return { liked_by_me: liked, like_count: like }; },
    onError: (_e, _on, before) => { if (before) apply(before); },
    onSuccess: apply,
  });
  const again = () => { void qc.invalidateQueries({ queryKey: key }); void qc.invalidateQueries({ queryKey: ["feed", "posts"] }); void qc.invalidateQueries({ queryKey: ["feed", "post"] }); };
  const add = useMutation({ mutationFn: (body: string) => api(`${url}/comments`, { method: "POST", body: JSON.stringify({ body }) }), onSuccess: () => { setText(""); again(); } });
  const del = useMutation({ mutationFn: (id: string) => api<void>(`/api/v1/comments/${encodeURIComponent(id)}`, { method: "DELETE" }), onSuccess: again });
  const submit = (e: FormEvent) => { e.preventDefault(); const t = text.trim(); if (t && !add.isPending) add.mutate(t); };
  return (
    <div className="pact">
      <div className="pact-row">
        <button type="button" className={`pact-b${liked ? " on" : ""}`} aria-pressed={liked} aria-label={`좋아요 ${like}개`} disabled={heart.isPending} onClick={() => heart.mutate(!liked)}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill={liked ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true"><path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" /></svg>
        </button>
        <button type="button" className="pact-b" aria-expanded={open} aria-label={`댓글 ${comment}개`} onClick={() => setOpen(!open)}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 5h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-4 3V6" /></svg>
        </button>
      </div>
      <p style={{ margin: "0 0 2px", fontSize: 14, fontWeight: 700 }}>좋아요 {like}개</p>
      {caption}
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} style={{ display: "block", minHeight: 34, padding: 0, border: 0, background: "none", color: "var(--ink2)", fontSize: 13, cursor: "pointer" }}>{comment ? `댓글 ${comment}개 모두 보기` : "댓글 달기"}</button>
      {heart.isError && <p className="err" role="alert">좋아요를 저장하지 못했어요. 다시 눌러 주세요.</p>}
      {open && (
        <div className="pact-c">
          {list.isPending ? <p className="small">댓글을 불러오고 있어요.</p> : list.isError ? <p className="err" role="alert">댓글을 불러오지 못했어요. <button type="button" className="textbtn" onClick={() => list.refetch()}>다시 불러오기</button></p>
            : comments.length === 0 ? <p className="small">아직 댓글이 없어요.</p>
            : <ul>{comments.map((c) => (
                <li key={c.id}>
                  <p className="pact-h"><b>{c.author_label}</b><span>{when(c.created_at)}</span>{c.can_delete && <button type="button" className="textbtn" disabled={del.isPending} onClick={() => del.mutate(c.id)}>지우기</button>}</p>
                  <p>{c.body}</p>
                </li>
              ))}</ul>}
          {list.hasNextPage && <button type="button" className="textbtn" disabled={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>{list.isFetchingNextPage ? "불러오는 중" : "댓글 더 보기"}</button>}
          <form onSubmit={submit}>
            <input value={text} onChange={(e) => setText(e.target.value)} maxLength={1000} placeholder="댓글 쓰기" aria-label="댓글 쓰기" enterKeyHint="send" />
            <button type="submit" className="btn primary" disabled={!text.trim() || add.isPending}>{add.isPending ? "올리는 중" : "올리기"}</button>
          </form>
          {add.isError && <p className="err" role="alert">댓글을 올리지 못했어요. 쓴 글은 그대로 있어요.</p>}
          {del.isError && <p className="err" role="alert">댓글을 지우지 못했어요. 다시 눌러 주세요.</p>}
        </div>
      )}
    </div>
  );
}
