import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { ago } from "./parts";

export type Comment = {
  id: string; body: string; author_label: string; created_at: string; can_delete: boolean;
  parent_id: string | null; reply_to_label: string | null; like_count: number; liked_by_me: boolean; deleted: boolean;
};
type Likes = Pick<Comment, "like_count" | "liked_by_me">;
/** 쓰던 글과 답글을 받을 댓글. 화면을 오가도 남겨야 해서 부르는 쪽이 갖는다 */
export type Draft = { text: string; to?: { id: string; who: string } };
export const NO_DRAFT: Draft = { text: "" };

/** 답글이 이만큼을 넘으면 처음에는 접어 둔다 */
const SHOWN = 2;

/** 원댓글과 그 답글로 묶는다. 순서는 서버가 준 그대로다 */
export function threads(items: Comment[]) {
  const roots = items.filter((c) => !c.parent_id);
  return roots.map((root) => ({ root, replies: items.filter((c) => c.parent_id === root.id) }));
}
/** "민준 보호자님에게", "별빛반 선생님에게", 동네 글의 내 댓글이면 "내 댓글에" */
export const toWhom = (who: string) => who === "나" ? "내 댓글에" : `${who}${who.endsWith("님") ? "" : "님"}에게`;

async function load(url: string) {
  const all: Comment[] = [];
  for (let page = 1; ; page++) {
    const r = await api<{ items: Comment[]; total: number }>(`${url}/comments?size=100&page=${page}`);
    all.push(...r.items);
    if (!r.items.length || all.length >= r.total) return all;
  }
}

/** 댓글과 답글(12/30 태웅: 인스타처럼 답글은 그 댓글 밑에, 하트는 댓글마다). 학부모·선생님·원장 화면이 모두 이것을 쓴다.
    onChange: 댓글 수가 바뀌었으니 글 목록을 다시 읽으라고 알린다. town: 동네에도 공개된 우리 원 글이라, 쓰기 전에 누가 보는지 알린다 */
export function Comments({ postId, town = false, persisted = false, draft, setDraft, onChange }: { postId: string; town?: boolean; persisted?: boolean; draft: Draft; setDraft: (d: Draft) => void; onChange: () => void }) {
  const qc = useQueryClient();
  const key = ["feed", "comments", postId];
  const url = `/api/v1/posts/${encodeURIComponent(postId)}`;
  const list = useQuery({ queryKey: key, queryFn: () => load(url) });
  const [opened, setOpened] = useState<string[]>([]);
  const [fail, setFail] = useState("");
  const input = useRef<HTMLInputElement>(null);
  /* 방금 올린 말이 보이는 자리로 옮긴다. 답글은 목록 가운데에 끼어든다 */
  const [added, setAdded] = useState("");
  const box = useRef<HTMLUListElement>(null);
  useEffect(() => { if (added) box.current?.querySelector(`[data-id="${added}"]`)?.scrollIntoView({ block: "nearest" }); }, [added, list.data]);

  /* 답글을 고르면 입력칸으로 가고, 아래 메뉴에 가리지 않게 올린다 */
  const target = draft.to?.id;
  const first = useRef(target);
  useEffect(() => {
    if (target && target !== first.current) { input.current?.focus({ preventScroll: true }); input.current?.form?.scrollIntoView({ block: "nearest" }); }
    first.current = target;
  }, [target]);

  const again = () => { void qc.invalidateQueries({ queryKey: key }); onChange(); };
  const apply = (id: string, likes: Likes) => qc.setQueryData<Comment[]>(key, (cs) => cs?.map((c) => c.id === id ? { ...c, like_count: likes.like_count, liked_by_me: likes.liked_by_me } : c));
  /* 누르자마자 바뀌고, 저장에 실패하면 되돌린다 */
  const heart = useMutation({
    mutationFn: (c: Comment) => api<Likes>(`/api/v1/comments/${encodeURIComponent(c.id)}/like`, { method: c.liked_by_me ? "DELETE" : "PUT" }),
    onMutate: (c) => { setFail(""); void qc.cancelQueries({ queryKey: key }); apply(c.id, { liked_by_me: !c.liked_by_me, like_count: Math.max(0, c.like_count + (c.liked_by_me ? -1 : 1)) }); },
    onError: (_e, c) => { apply(c.id, c); setFail("좋아요를 저장하지 못했어요. 다시 눌러 주세요."); },
    onSuccess: (likes, c) => apply(c.id, likes),
  });
  const add = useMutation({
    mutationFn: (d: Draft) => api<{ comment: Comment }>(`${url}/comments`, { method: "POST", body: JSON.stringify({ body: d.text.trim(), ...(d.to && { reply_to: d.to.id }) }) }),
    onMutate: () => setFail(""),
    onSuccess: ({ comment }) => { setDraft(NO_DRAFT); if (comment.parent_id) setOpened((ids) => [...ids, comment.parent_id!]); setAdded(comment.id); again(); },
    onError: (e, d) => {
      sent.current = undefined;
      const gone = d.to && e instanceof ApiError && e.status === 404;
      if (gone) { setDraft({ text: d.text }); again(); }
      setFail(gone ? "그사이 지운 댓글이라 답글을 달 수 없어요. 쓴 글은 그대로 있어요." : "댓글을 올리지 못했어요. 쓴 글은 그대로 있어요.");
    },
  });
  const del = useMutation({
    mutationFn: (id: string) => api<void>(`/api/v1/comments/${encodeURIComponent(id)}`, { method: "DELETE" }),
    onMutate: () => setFail(""),
    onSuccess: (_r, id) => { if (draft.to?.id === id) setDraft({ text: draft.text }); again(); },
    onError: () => setFail("댓글을 지우지 못했어요. 다시 눌러 주세요."),
  });
  /* 빠르게 두 번 누르면 '올리는 중'이 그려지기 전에 또 눌린다. 같은 글은 한 번만 보내고, 실패했을 때만 다시 보낸다 */
  const sent = useRef<Draft>(undefined);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!draft.text.trim() || add.isPending || sent.current === draft) return;
    sent.current = draft;
    add.mutate(draft);
  };

  const row = (c: Comment) => c.deleted ? <p className="cmt-gone">{c.body}</p> : (
    <div className={`cmt-i${draft.to?.id === c.id ? " on" : ""}`} data-id={c.id}>
      <span className="cmt-av" aria-hidden>{c.author_label.slice(0, 1)}</span>
      <div className="cmt-b">
        <p className="cmt-h"><b>{c.author_label}</b> <time dateTime={c.created_at}>{ago(c.created_at)}</time></p>
        <p className="cmt-t">{c.reply_to_label && <><span className="cmt-at">{c.reply_to_label}</span> </>}{c.body}</p>
        <p className="cmt-f">
          <button type="button" onClick={() => { setDraft({ ...draft, to: { id: c.id, who: c.author_label } }); if (target === c.id) input.current?.focus(); }}>답글 달기</button>
          {c.can_delete && <button type="button" disabled={del.isPending} onClick={() => del.mutate(c.id)}>지우기</button>}
        </p>
      </div>
      <button type="button" className={`cmt-like${c.liked_by_me ? " on" : ""}`} aria-pressed={c.liked_by_me} aria-label={`${c.author_label} 댓글 좋아요 ${c.like_count}개`}
        disabled={heart.isPending && heart.variables.id === c.id} onClick={() => heart.mutate(c)}>
        <svg width="16" height="16" viewBox="0 0 24 24" fill={c.liked_by_me ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2" strokeLinejoin="round" aria-hidden="true"><path d="M12 20s-7.5-4.6-7.5-10A4.3 4.3 0 0 1 12 7.2 4.3 4.3 0 0 1 19.5 10c0 5.4-7.5 10-7.5 10z" /></svg>
        {c.like_count > 0 && <span>{c.like_count}</span>}
      </button>
    </div>
  );

  return (
    <div className="cmt">
      {list.isPending ? <p className="cmt-s">댓글을 불러오고 있어요.</p>
        : list.isError ? <p className="cmt-e" role="alert">댓글을 불러오지 못했어요. <button type="button" onClick={() => void list.refetch()}>다시 불러오기</button></p>
        : list.data.length === 0 ? <p className="cmt-s">아직 댓글이 없어요. 첫 댓글을 남겨 보세요.</p>
        : <ul className="cmt-l" ref={box}>{threads(list.data).map(({ root, replies }) => {
            const many = replies.length > SHOWN, open = !many || opened.includes(root.id);
            return (
              <li key={root.id}>
                {row(root)}
                {open && replies.length > 0 && <ul className="cmt-r">{replies.map((c) => <li key={c.id}>{row(c)}</li>)}</ul>}
                {many && <button type="button" className="cmt-more" aria-expanded={open} onClick={() => setOpened(open ? opened.filter((id) => id !== root.id) : [...opened, root.id])}>{open ? "답글 접기" : `답글 ${replies.length}개 보기`}</button>}
              </li>
            );
          })}</ul>}
      <form onSubmit={submit}>
        {town && <p className="cmt-town">동네에도 공개된 글이에요. 다른 원 보호자도 댓글을 볼 수 있어요.</p>}
        {draft.to && <p className="cmt-to"><span>{toWhom(draft.to.who)} 답글</span><button type="button" aria-label="답글 그만두기" onClick={() => setDraft({ text: draft.text })}><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" /></svg></button></p>}
        <input ref={input} data-nodraft={persisted ? "" : undefined} value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} maxLength={1000} placeholder={draft.to ? "답글 쓰기" : "댓글 쓰기"} aria-label={draft.to ? "답글 쓰기" : "댓글 쓰기"} enterKeyHint="send" />
        <button type="submit" disabled={!draft.text.trim() || add.isPending}>{add.isPending ? "올리는 중" : "올리기"}</button>
      </form>
      {fail && <p className="cmt-e" role="alert">{fail}</p>}
    </div>
  );
}
