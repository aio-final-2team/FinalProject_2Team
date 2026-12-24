import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, fetchBlobUrl, type ApiError } from "@/api/client";
import { Button } from "@/components/Button";
import { nameI } from "@/domain/notes";

type GrowthVideo = {
  id: string;
  child_id: string;
  status: "queued" | "running" | "done" | "failed" | "expired";
  created_at: string;
  size_bytes: number | null;
  error: string | null;
  file_url: string | null;
};

export function GrowthVideoCard({ childId, viewerId, childName }: { childId: string; viewerId?: string; childName: string }) {
  const storageKey = `yuchion.growth-video.${viewerId ?? "unknown"}.${childId}`;
  const [videoId, setVideoId] = useState(() => {
    try { return sessionStorage.getItem(storageKey); } catch { return null; }
  });
  /* 12/24 QA: 화면을 나갔다 오면(새 창·앱 다시 열기) 다시 만들어야 했다. 기억한 영상이 없으면 서버에서 이 아이의 가장 최근 영상을 찾는다 */
  const made = useQuery({
    queryKey: ["growth-videos", childId],
    queryFn: () => api<{ items: GrowthVideo[] }>(`/api/v1/children/${encodeURIComponent(childId)}/growth-videos`),
    enabled: !videoId,
  });
  useEffect(() => { const id = made.data?.items[0]?.id; if (!videoId && id) setVideoId(id); }, [made.data, videoId]);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [fileError, setFileError] = useState(false);
  const [fileLoading, setFileLoading] = useState(false);
  const detail = useQuery({
    queryKey: ["growth-video", videoId],
    queryFn: () => api<GrowthVideo>(`/api/v1/growth-videos/${encodeURIComponent(videoId!)}`),
    enabled: !!videoId,
    refetchInterval: query => ["queued", "running"].includes(query.state.data?.status ?? "") ? 3000 : false,
  });
  const create = useMutation({
    mutationFn: () => api<GrowthVideo>(`/api/v1/children/${encodeURIComponent(childId)}/growth-videos`, { method: "POST" }),
    onSuccess: video => {
      setVideoId(video.id);
      setFileError(false);
      setVideoUrl(null);
      try { sessionStorage.setItem(storageKey, video.id); } catch { /* 이번 화면에서만 이어서 본다 */ }
    },
  });
  useEffect(() => () => { if (videoUrl) URL.revokeObjectURL(videoUrl); }, [videoUrl]);
  const openFile = async () => {
    const fileUrl = detail.data?.file_url;
    if (!fileUrl) return;
    setFileLoading(true);
    setFileError(false);
    try { setVideoUrl(await fetchBlobUrl(fileUrl)); }
    catch { setFileError(true); }
    finally { setFileLoading(false); }
  };
  const status = detail.data?.status;
  const createError = create.error as ApiError | null;

  return <section aria-label="성장 영상" className="mt-8 rounded-lg bg-tint p-4">
    <h3 className="text-callout font-bold">{nameI(childName)} 성장 영상</h3>
    <p className="mt-1 text-footnote text-ink2">우리 아이 앨범의 최근 사진으로 영상을 만들어요.</p>
    {!videoId && <p className="mt-2 text-footnote text-ink2">앨범에 볼 수 있는 사진이 3장 이상 있어야 해요.</p>}
    {detail.isPending && videoId && <p role="status" className="mt-3 text-footnote text-ink2">영상 상태를 확인하고 있어요.</p>}
    {detail.isError && <p role="alert" className="mt-3 text-footnote text-danger">영상 상태를 불러오지 못했어요. 다시 만들거나 잠시 후 다시 확인해 주세요.</p>}
    {(status === "queued" || status === "running") && <p role="status" className="mt-3 text-footnote text-ink2">영상을 만들고 있어요. 이 화면에서 완료되면 알려 드릴게요.</p>}
    {status === "done" && <div className="mt-3 grid gap-2">
      {videoUrl ? <video controls playsInline src={videoUrl} className="w-full rounded-md bg-ink" aria-label={`${childName} 성장 영상`} />
        : <Button type="button" size="sm" loading={fileLoading} onClick={openFile}>영상 보기</Button>}
      {fileError && <p role="alert" className="text-footnote text-danger">영상을 열지 못했어요. 다시 시도해 주세요.</p>}
    </div>}
    {(status === "failed" || status === "expired") && <p role="alert" className="mt-3 text-footnote text-ink2">{detail.data?.error ?? "영상을 만들지 못했어요. 다시 만들어 주세요."}</p>}
    {((!videoId && !made.isPending) || status === "failed" || status === "expired" || detail.isError) && <Button type="button" size="sm" className="mt-3" loading={create.isPending} onClick={() => create.mutate()}>
      {videoId ? "다시 만들기" : "성장 영상 만들기"}
    </Button>}
    {create.isError && <p role="alert" className="mt-2 text-footnote text-danger">{createError?.status === 422 ? "앨범에 볼 수 있는 사진이 3장 이상 있는지 확인해 주세요." : "영상 만들기를 시작하지 못했어요. 다시 시도해 주세요."}</p>}
  </section>;
}
