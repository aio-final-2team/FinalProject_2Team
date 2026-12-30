import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { Photo } from "@/api/feed";
import { Button } from "@/components/Button";
import { QueryState } from "@/components/QueryState";
import { NeighborhoodActions, type NeighborhoodPost } from "@/v2/parent/NeighborhoodActions";
import { PhotoCarousel } from "./parts";

export { NeighborhoodActions } from "@/v2/parent/NeighborhoodActions";

type Page = { items: NeighborhoodPost[]; total: number; page: number; size: number };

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
