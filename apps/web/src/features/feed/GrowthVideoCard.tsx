import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, fetchBlobUrl, type ApiError } from "@/api/client";
import type { Photo } from "@/api/feed";
import { kstDay } from "@/api/staff";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Button } from "@/components/Button";
import { nameI } from "@/domain/notes";

export type GrowthVideoPhoto = {
  file_url: string;
  created_at: string;
  lane: "class" | "org";
};

type GrowthVideo = {
  id: string;
  child_id: string;
  status: "queued" | "running" | "done" | "failed" | "expired";
  created_at: string;
  size_bytes: number | null;
  error: string | null;
  file_url: string | null;
  photos?: GrowthVideoPhoto[];
};

const MIN_VIDEO_PHOTOS = 3;
const MAX_VIDEO_PHOTOS = 12;

function isoFraction(iso: string): string {
  const m = /\.(\d+)/.exec(iso);
  return (m ? m[1] : "").slice(0, 9).padEnd(9, "0");
}

function comparePhotoOrderDesc(a: { created_at: string; id: string }, b: { created_at: string; id: string }): number {
  const msDiff = Date.parse(b.created_at) - Date.parse(a.created_at);
  if (msDiff !== 0) return msDiff;
  const fracA = isoFraction(a.created_at);
  const fracB = isoFraction(b.created_at);
  if (fracB !== fracA) return fracB < fracA ? -1 : 1;
  const idA = a.id.toLowerCase();
  const idB = b.id.toLowerCase();
  return idB < idA ? -1 : idB > idA ? 1 : 0;
}

/** 서버(core/growth_videos.create)와 같은 규칙: 보호자가 볼 수 있는 우리 반·원 소식 아이 사진 중 최근 최대 12장을 오래된 순으로 고른다 */
export function videoSourcePhotos(
  classPhotos?: Pick<Photo, "id" | "file_url" | "created_at" | "media_type">[],
  orgPhotos?: Pick<Photo, "id" | "file_url" | "created_at" | "media_type">[],
): GrowthVideoPhoto[] {
  const byId = new Map<string, GrowthVideoPhoto & { id: string }>();
  for (const [lane, list] of [["org", orgPhotos ?? []], ["class", classPhotos ?? []]] as const) {
    for (const p of list) {
      if (!p.media_type || p.media_type.startsWith("image/")) {
        byId.set(p.id, { id: p.id, file_url: p.file_url, created_at: p.created_at, lane });
      }
    }
  }
  return [...byId.values()]
    .sort(comparePhotoOrderDesc)
    .slice(0, MAX_VIDEO_PHOTOS)
    .reverse()
    .map(({ file_url, created_at, lane }) => ({ file_url, created_at, lane }));
}

const shortMd = (iso: string) => {
  const d = kstDay(iso);
  return `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}`;
};
const laneLabel = (lane: "class" | "org") => (lane === "org" ? "원 소식" : "우리 반");

function SourceStrip({ photos, label }: { photos: GrowthVideoPhoto[]; label: string }) {
  if (!photos.length) return null;
  return (
    <ul aria-label={label} className="mt-2 flex gap-2 overflow-x-auto pb-1">
      {photos.map((p, index) => (
        <li key={`${p.file_url}-${index}`} className="w-16 shrink-0">
          <AuthPhoto photo={{ file_url: p.file_url }} alt="" className="size-16 rounded-md" />
          <p className="mt-1 text-caption leading-tight text-ink2 tabular-nums">
            <span className="block">{shortMd(p.created_at)}</span>
            <span className="block">{laneLabel(p.lane)}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}

export function GrowthVideoCard({
  childId,
  viewerId,
  childName,
  sourcePhotos,
  sourceLoading = false,
  sourceError = false,
  onRetrySources,
  albumCount,
}: {
  childId: string;
  viewerId?: string;
  childName: string;
  sourcePhotos?: GrowthVideoPhoto[];
  sourceLoading?: boolean;
  sourceError?: boolean;
  onRetrySources?: () => void;
  albumCount?: number;
}) {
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
  const activeId = videoId ?? made.data?.items[0]?.id ?? null;
  useEffect(() => { const id = made.data?.items[0]?.id; if (!videoId && id) setVideoId(id); }, [made.data, videoId]);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [fileError, setFileError] = useState(false);
  const [fileLoading, setFileLoading] = useState(false);
  const detail = useQuery({
    queryKey: ["growth-video", activeId],
    queryFn: () => api<GrowthVideo>(`/api/v1/growth-videos/${encodeURIComponent(activeId!)}`),
    enabled: !!activeId,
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
  const current = detail.data ?? (made.data?.items[0]?.id === activeId ? made.data.items[0] : undefined);
  const openFile = async () => {
    const fileUrl = current?.file_url;
    if (!fileUrl) return;
    setFileLoading(true);
    setFileError(false);
    try { setVideoUrl(await fetchBlobUrl(fileUrl)); }
    catch { setFileError(true); }
    finally { setFileLoading(false); }
  };
  const status = current?.status;
  const createError = create.error as ApiError | null;
  const usedPhotos = current?.photos ?? [];
  const canCreate = (!activeId && !made.isPending) || status === "failed" || status === "expired" || detail.isError;
  const hasSourceInfo = sourcePhotos !== undefined && !sourceLoading && !sourceError;
  const notEnough = hasSourceInfo && sourcePhotos.length < MIN_VIDEO_PHOTOS;
  const hasUnsharedAlbumPhotos = hasSourceInfo && albumCount !== undefined && albumCount > sourcePhotos.length;

  return <section aria-label="성장 영상" className="mt-8 rounded-lg bg-tint p-4">
    <h3 className="text-callout font-bold">{nameI(childName)} 성장 영상</h3>
    <p className="mt-1 text-footnote text-ink2">우리 반·원 소식에 올라온 {nameI(childName)} 사진 최근 {MIN_VIDEO_PHOTOS}~{MAX_VIDEO_PHOTOS}장으로 만들어요.</p>
    {canCreate && (
      sourceError ? (
        <div className="mt-2 grid grid-cols-1 gap-2">
          <p role="alert" className="text-footnote text-danger">소식 사진 목록을 불러오지 못했어요. 다시 불러오거나 바로 만들기를 눌러 확인할 수 있어요.</p>
          {onRetrySources && <div><Button type="button" variant="gray" size="sm" onClick={onRetrySources}>다시 불러오기</Button></div>}
        </div>
      ) : hasSourceInfo ? (
        notEnough ? (
          <>
            <p className="mt-2 text-footnote text-ink2">지금 소식에 올라온 {nameI(childName)} 사진이 {sourcePhotos.length}장이라 {MIN_VIDEO_PHOTOS}장 이상 있어야 만들 수 있어요.</p>
            {hasUnsharedAlbumPhotos && <p className="mt-1 text-footnote text-ink2">선생님이 보낸 사진은 사진 탭에서 '우리 반에 올리기'로 올리면 영상에 넣을 수 있어요.</p>}
            <SourceStrip photos={sourcePhotos} label="성장 영상에 들어갈 사진" />
          </>
        ) : (
          <>
            <p className="mt-2 text-footnote text-ink2">소식 사진 {sourcePhotos.length}장으로 만들 수 있어요 · 오래된 순</p>
            <SourceStrip photos={sourcePhotos} label="성장 영상에 들어갈 사진" />
          </>
        )
      ) : !activeId ? (
        <p className="mt-2 text-footnote text-ink2">소식에 올라온 사진이 {MIN_VIDEO_PHOTOS}장 이상 있어야 해요.</p>
      ) : null
    )}
    {detail.isPending && activeId && !current && <p role="status" className="mt-3 text-footnote text-ink2">영상 상태를 확인하고 있어요.</p>}
    {detail.isError && <p role="alert" className="mt-3 text-footnote text-danger">영상 상태를 불러오지 못했어요. 다시 만들거나 잠시 후 다시 확인해 주세요.</p>}
    {(status === "queued" || status === "running") && (
      <>
        <p role="status" className="mt-3 text-footnote text-ink2">영상을 만들고 있어요. 이 화면에서 완료되면 알려 드릴게요.</p>
        {usedPhotos.length > 0 && (
          <>
            <p className="mt-2 text-footnote text-ink2">소식 사진 {usedPhotos.length}장으로 만들고 있어요 · 오래된 순</p>
            <SourceStrip photos={usedPhotos} label="성장 영상에 쓰인 사진" />
          </>
        )}
      </>
    )}
    {status === "done" && <div className="mt-3 grid grid-cols-1 gap-2">
      {current?.photos === undefined && <p className="text-footnote text-ink2">사용한 사진 목록을 확인할 수 없어요. 영상은 그대로 볼 수 있어요.</p>}
      {usedPhotos.length > 0 && (
        <div>
          <p className="text-footnote text-ink2">소식 사진 {usedPhotos.length}장으로 만든 영상이에요 · 오래된 순</p>
          <SourceStrip photos={usedPhotos} label="성장 영상에 쓰인 사진" />
        </div>
      )}
      {videoUrl ? <video controls playsInline src={videoUrl} className="w-full rounded-md bg-ink" aria-label={`${childName} 성장 영상`} />
        : <Button type="button" size="sm" loading={fileLoading} onClick={openFile}>영상 보기</Button>}
      {fileError && <p role="alert" className="text-footnote text-danger">영상을 열지 못했어요. 다시 시도해 주세요.</p>}
    </div>}
    {(status === "failed" || status === "expired") && <p role="alert" className="mt-3 text-footnote text-ink2">{current?.error ?? "영상을 만들지 못했어요. 다시 만들어 주세요."}</p>}
    {canCreate && <Button type="button" size="sm" className="mt-3" disabled={notEnough} loading={create.isPending} onClick={() => create.mutate()}>
      {activeId ? "다시 만들기" : "성장 영상 만들기"}
    </Button>}
    {create.isError && <p role="alert" className="mt-2 text-footnote text-danger">{createError?.status === 422 ? `우리 반·원 소식에 올라온 사진이 ${MIN_VIDEO_PHOTOS}장 이상 있는지 확인해 주세요.` : "영상 만들기를 시작하지 못했어요. 다시 시도해 주세요."}</p>}
  </section>;
}
