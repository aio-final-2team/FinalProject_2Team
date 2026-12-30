import { useRef } from "react";
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { api, fetchBlobUrl } from "./client";
import { fitPhotos, UPLOAD_MS } from "@/lib/photoFile";

/** 피드·앨범 (API 38~49, 문서 3.29 [제안]). 우리 반 글에는 author_label(예: 하늘이 보호자)이 온다 */
export type Photo = { id: string; post_id: string; media_type: string; size_bytes: number; created_at: string; file_url: string; same_file_key?: string | null };
export type Post = { id: string; lane: "class" | "org"; classroom_id: string | null; author_id: string; author_label?: string | null; body: string; status: "published" | "hidden"; share_neighborhood?: boolean; created_at: string; photos: Photo[]; comment_count?: number };
export const isOwnPost = (post: Pick<Post, "author_id">, userId?: string) => !!userId && post.author_id === userId;

export type Lane = { kind: "class" | "org"; id: string };
type Page<T> = { items: T[]; total: number; page: number; size: number };

/** 서버 규칙: 사진 0~10장, 형식은 jpeg·png·webp. 장당 5MiB는 보낼 때 맞춘다(lib/photoFile) */
export const MAX_PHOTOS = 10;
export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];

const base = (l: Lane) => `/api/v1/${l.kind === "class" ? "classrooms" : "organizations"}/${l.id}`;

export const usePosts = (l?: Lane) =>
  useQuery({ queryKey: ["feed", "posts", l?.kind, l?.id], queryFn: () => api<Page<Post>>(`${base(l!)}/posts?size=50`).then((r) => r.items), enabled: !!l });

export const useAlbum = (l?: Lane, childId?: string) =>
  useQuery({
    queryKey: ["feed", "album", l?.kind, l?.id, childId ?? "all"],
    queryFn: () => api<Page<Photo>>(`${base(l!)}/albums?size=100${childId ? `&child_id=${childId}` : ""}`).then((r) => r.items),
    enabled: !!l,
  });

/** 올린 사람이 아이를 직접 표시한다(사진 AI 전). tags는 파일 순서대로 아이 ID 배열 */
export function useCreatePost(l?: Lane) {
  const qc = useQueryClient();
  const pending = useRef<Promise<{ post: Post }> | null>(null);
  return useMutation({
    mutationFn: (v: { body: string; files: File[]; tags: string[][]; notify?: boolean }) => {
      if (pending.current) return pending.current;
      pending.current = (async () => {
        const f = new FormData();
        f.set("body", v.body);
        if (l?.kind === "org" && v.notify !== undefined) f.set("notify", String(v.notify));
        (await fitPhotos(v.files)).forEach((x) => f.append("files", x));
        f.set("child_ids", JSON.stringify(v.tags));
        return api<{ post: Post }>(`${base(l!)}/posts`, { method: "POST", body: f, signal: AbortSignal.timeout(UPLOAD_MS) });
      })().finally(() => { pending.current = null; });
      return pending.current;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["feed"] }),
  });
}

/** 내린 글의 댓글은 펼쳐져 있어도 다시 읽지 않는다(서버에 없어서 404가 난다) */
const rereadFeed = (qc: QueryClient, gone: string) => qc.invalidateQueries({ queryKey: ["feed"], predicate: ({ queryKey: k }) => !(k[1] === "comments" && k[2] === gone) });

export function useDeletePost() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (id: string) => api<void>(`/api/v1/posts/${id}`, { method: "DELETE" }), onSuccess: (_r, id) => { void rereadFeed(qc, id); } });
}

/** 원장만, 원 칸 글만 숨길 수 있다 */
export function useHidePost() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api<{ post: Post }>(`/api/v1/posts/${id}`, { method: "PATCH", body: JSON.stringify({ status: "hidden" }) }),
    onSuccess: (_r, id) => { void rereadFeed(qc, id); },
  });
}

/** 사진 한 장을 토큰 붙여 받아 브라우저 임시 주소로 바꾼다. 한 번 받으면 다시 받지 않는다 */
export const usePhotoUrl = (fileUrl: string) => useQuery({ queryKey: ["photo", fileUrl], queryFn: () => fetchBlobUrl(fileUrl), enabled: !!fileUrl, staleTime: Infinity, gcTime: 10 * 60_000, retry: 1 });
