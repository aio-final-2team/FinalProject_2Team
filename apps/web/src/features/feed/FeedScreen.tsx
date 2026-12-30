import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { api } from "@/api/client";
import { useChildren } from "@/api/notes";
import { useAlbum, useDeletePost, useHidePost, usePosts, type Lane, type Photo, type Post } from "@/api/feed";
import { useSession } from "@/app/session";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { AuthPhoto } from "@/components/AuthPhoto";
import { ScreenTop } from "@/components/ScreenTop";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { Sheet } from "@/components/Sheet";
import { StateView } from "@/components/StateView";
import { useToast } from "@/components/Toast";
import type { Role } from "@/domain/types";
import { NeighborhoodFeed } from "./NeighborhoodFeed";
import { ComposeSheet, type Kid } from "./ComposeSheet";
import { PhotoViewer, PostCard } from "./parts";
import { ChildAlbum } from "./ChildAlbum";
import { ClassCommunity } from "./ClassCommunity";
import { Comments, NO_DRAFT } from "./Comments";

type TabKey = "class" | "org" | "neighborhood" | "album" | "mine";
const TABS: Record<Role, { key: TabKey; label: string }[]> = {
  parent: [{ key: "class", label: "우리 반" }, { key: "org", label: "원 소식" }, ...(SHOW_OPTIONAL_FEATURES ? [{ key: "neighborhood" as const, label: "동네" }] : []), { key: "mine", label: "아이 사진" }],
  teacher: [{ key: "org", label: "원 소식" }, { key: "album", label: "앨범" }],
  director: [{ key: "org", label: "원 소식" }, { key: "album", label: "앨범" }],
};
type Me = { children: { id: string; display_name: string; classroom_id: string }[] };

/**
 * 소식(피드)과 앨범 (API 38~49 [제안]). 사진 AI가 없어서 올리는 사람이 아이를 직접 고른다.
 * 반 칸은 그 반 보호자만 읽고 쓰고(교사는 403), 원 칸은 같은 원 교직원과 보호자가 쓴다.
 */
export function FeedScreen({ role }: { role: Role }) {
  const { user } = useSession();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const came = useRef(false); /* 알림에서 온 글로 한 번만 옮긴다 */
  const tabs = TABS[role];
  const tab = (tabs.find((t) => t.key === params.get("tab"))?.key ?? tabs[0].key) as TabKey;

  const me = useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/api/v1/me"), enabled: role === "parent" });
  const classKids = useChildren(role === "teacher" ? user?.classroom_ids[0] : undefined);
  const myKids = me.data?.children ?? [];
  const kids: Kid[] = role === "parent" ? myKids : (classKids.data ?? []);

  const classLane: Lane | undefined = role === "parent" && myKids[0] ? { kind: "class", id: myKids[0].classroom_id } : undefined;
  const orgLane: Lane | undefined = user ? { kind: "org", id: user.org_id } : undefined;
  const lane = tab === "class" ? classLane : tab === "org" || tab === "album" ? orgLane : undefined;

  const posts = usePosts(tab === "album" || tab === "neighborhood" ? undefined : lane);
  const album = useAlbum(tab === "album" ? lane : undefined);
  const del = useDeletePost();
  const hide = useHidePost();

  const [compose, setCompose] = useState(false);
  const [viewer, setViewer] = useState<{ photos: Photo[]; index: number } | null>(null);
  const [confirm, setConfirm] = useState<{ kind: "delete" | "hide"; post: Post } | null>(null);
  const [shareTarget, setShareTarget] = useState<Post | null>(null);
  const share = useMutation({
    mutationFn: ({ id, shared }: { id: string; shared: boolean }) => api<{ post: Post; notice: string | null }>(`/api/v1/posts/${encodeURIComponent(id)}/neighborhood`, {
      method: "PATCH", body: JSON.stringify({ share_neighborhood: shared }),
    }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ["feed"] });
      setShareTarget(null);
      toast({ kind: "ok", title: result.post.share_neighborhood ? "동네에 공유했어요" : "동네 공유를 해제했어요" });
    },
    onError: () => toast({ kind: "error", title: "공유 상태를 바꾸지 못했어요", sub: "잠시 후 다시 시도해 주세요" }),
  });

  const audience = role === "parent" ? "parent" : "staff";
  const laneLabel = tab === "class" ? "우리 반 소식" : "원 전체 소식";
  const waiting = role === "parent" ? [me] : [];

  const actionOf = (p: Post) => {
    if (p.author_id === user?.id) return { label: "삭제", run: () => setConfirm({ kind: "delete", post: p }) };
    if (role === "director" && p.lane === "org") return { label: "숨기기", run: () => setConfirm({ kind: "hide", post: p }) };
    return undefined;
  };
  const doConfirm = () => {
    if (!confirm) return;
    const { kind, post } = confirm;
    const run = kind === "delete" ? del : hide;
    run.mutate(post.id, {
      onSuccess: () => { setConfirm(null); toast({ kind: "ok", title: kind === "delete" ? "글을 지웠어요" : "글을 숨겼어요" }); },
      onError: () => { setConfirm(null); toast({ kind: "error", title: kind === "delete" ? "글을 지우지 못했어요" : "글을 숨기지 못했어요", sub: "연결을 확인하고 다시 눌러 주세요" }); },
    });
  };

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-8">
      <ScreenTop
        audience={role === "parent" ? "parent" : "staff"}
        back={role === "teacher" ? { to: "/teacher/home", label: "홈" } : undefined}
        title={role === "parent" ? "소식과 사진" : "원 소식"}
        sub={role === "parent" ? "우리 반 이야기, 원 소식, 아이 사진을 모았어요" : "원 전체에 올라온 이야기와 사진이에요"}
        right={
          tab === "mine" || tab === "neighborhood" ? undefined : <button type="button" disabled={!lane} onClick={() => setCompose(true)} className="mr-1 inline-flex h-10 items-center gap-1.5 rounded-full bg-brand-fill px-4 text-callout font-semibold text-on-brand active:scale-95 disabled:opacity-50">
            <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M4 8a2 2 0 0 1 2-2h1.5l1.2-1.6A1 1 0 0 1 9.5 4h5a1 1 0 0 1 .8.4L16.5 6H18a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" /><circle cx="12" cy="12.5" r="3.2" /></svg>
            올리기
          </button>
        }
      />
      <div className="mb-4" />

      <div role="tablist" aria-label="사진 구성" className="mb-4 grid grid-flow-col gap-1 rounded-md bg-fill p-1">
        {tabs.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setParams({ tab: t.key }, { replace: true })} className={`h-9 rounded-sm text-footnote font-semibold ${tab === t.key ? "bg-card shadow-card" : "text-ink2"}`}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === "mine" ? (
        <ChildAlbum embedded />
      ) : tab === "neighborhood" ? (
        <NeighborhoodFeed onOpenPhoto={(photos, index) => setViewer({ photos, index })} />
      ) : tab === "album" ? (
        <>
          <QueryState queries={[...waiting, album]} skeleton={3} errorTitle="앨범을 불러오지 못했어요">
            {album.data && album.data.length > 0 ? (
              <ul className="grid grid-cols-3 gap-1 overflow-hidden rounded-lg">
                {album.data.map((p, i) => (
                  <li key={p.id}>
                    <button type="button" onClick={() => setViewer({ photos: album.data!, index: i })} aria-label={`사진 ${i + 1}장 크게 보기`} className="block w-full active:opacity-80">
                      <AuthPhoto photo={p} className="aspect-square w-full" />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <StateView kind="empty" audience={audience} title="아직 사진이 없어요" sub="글에 사진을 올리면 여기에 모여요" />
            )}
          </QueryState>
        </>
      ) : (
        <>
        {tab === "class" && (
          <p className="mb-3 flex items-start gap-2 rounded-lg bg-card p-3 text-footnote text-ink2 shadow-card">
            <Icon name="lock" className="mt-0.5 size-4 shrink-0" />
            <span className="break-keep">우리 반 부모님끼리만 보는 칸이에요. 선생님·원장님은 이 칸을 볼 수 없어요. 원에 할 말은 요청으로 보내 주세요.</span>
          </p>
        )}
        {SHOW_OPTIONAL_FEATURES && tab === "class" && classLane && <ClassCommunity key={classLane.id} classroomId={classLane.id} viewerId={user?.id} />}
        <QueryState queries={[...waiting, posts]} skeleton={3} errorTitle="소식을 불러오지 못했어요">
          {posts.data && posts.data.length > 0 ? (
            <div className="grid gap-3">
              {posts.data.map((p) => (
                <div key={p.id} ref={(el) => { if (el && params.get("post") === p.id && !came.current) { came.current = true; el.scrollIntoView(); } }}>
                  <PostCard post={p} mine={p.author_id === user?.id} action={actionOf(p)} onOpenPhoto={(i) => setViewer({ photos: p.photos, index: i })}>
                    {role === "director" && <PostTalk postId={p.id} town={SHOW_OPTIONAL_FEATURES && !!p.share_neighborhood} count={p.comment_count ?? 0} start={params.get("post") === p.id} />}
                  </PostCard>
                  {role === "parent" && tab === "org" && p.author_id === user?.id && <Button type="button" size="sm" variant="plain" className="mt-1" loading={share.isPending && share.variables?.id === p.id}
                    onClick={() => p.share_neighborhood ? share.mutate({ id: p.id, shared: false }) : setShareTarget(p)}>
                    {p.share_neighborhood ? "동네 공유 해제" : "동네에도 공유"}
                  </Button>}
                </div>
              ))}
            </div>
          ) : (
            <StateView kind="empty" audience={audience} title={role === "parent" ? (tab === "org" ? "아직 원 소식이 없어요" : "아직 우리 반 이야기가 없어요") : "아직 올라온 소식이 없어요"} sub={role === "parent" ? "새 글이 올라오면 여기에 보여요" : "첫 글을 올려 보세요"} />
          )}
        </QueryState>
        </>
      )}

      <ComposeSheet open={compose} onClose={() => setCompose(false)} lane={lane} kids={kids} laneLabel={laneLabel} />
      {viewer && <PhotoViewer photos={viewer.photos} index={viewer.index} onIndex={(i) => setViewer({ ...viewer, index: i })} onClose={() => setViewer(null)} />}
      <Sheet open={!!confirm} onClose={() => setConfirm(null)} title={confirm?.kind === "hide" ? "이 글을 숨길까요?" : "이 글을 지울까요?"}>
        <p className="text-footnote text-ink2">{confirm?.kind === "hide" ? "숨기면 모두에게 보이지 않아요." : "올린 사진도 함께 지워지고 되돌릴 수 없어요."}</p>
        <Button variant="danger" loading={del.isPending || hide.isPending} onClick={doConfirm}>{confirm?.kind === "hide" ? "숨기기" : "지우기"}</Button>
        <Button variant="plain" size="sm" onClick={() => setConfirm(null)}>취소</Button>
      </Sheet>
      <Sheet open={!!shareTarget} onClose={() => setShareTarget(null)} title="동네에도 공유할까요?">
        <p className="text-footnote text-ink2">같은 지역의 다른 원 학부모도 이 글과 사진을 볼 수 있어요.</p>
        <Button type="button" loading={share.isPending} onClick={() => shareTarget && share.mutate({ id: shareTarget.id, shared: true })}>공유하기</Button>
        <Button type="button" variant="plain" size="sm" onClick={() => setShareTarget(null)}>돌아가기</Button>
      </Sheet>
    </div>
  );
}

/** 글 카드 밑의 댓글(원장 원 소식). 알림에서 온 글은 펼친 채로 보인다 */
function PostTalk({ postId, town, count, start = false }: { postId: string; town: boolean; count: number; start?: boolean }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(start);
  const [draft, setDraft] = useState(NO_DRAFT);
  return (
    <div className="border-t border-sep px-3 py-2">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="min-h-11 text-footnote font-semibold text-ink2">{count ? `댓글 ${count}개 ${open ? "접기" : "보기"}` : "댓글 쓰기"}</button>
      {open && <Comments postId={postId} town={town} draft={draft} setDraft={setDraft} onChange={() => void qc.invalidateQueries({ queryKey: ["feed", "posts"] })} />}
    </div>
  );
}
