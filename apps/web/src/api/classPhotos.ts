import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

export type PhotoFace = { id: string; box: number[]; decision: "auto" | "ambiguous" | "unknown"; child_id: string | null; candidates: { child_id: string; percent: number }[] };
export type ClassPhoto = { id: string; status: "processing" | "blurry" | "ready" | "published" | "removed"; file_url: string; faces: PhotoFace[] };
type PhotoDay = { items: ClassPhoto[]; children: { child_id: string; photo_ids: string[] }[]; blurry: string[]; review: (PhotoFace & { photo_id: string })[]; unclassified: string[] };

export function useClassPhotos(cid: string, date: string) {
  const qc = useQueryClient();
  const key = ["class-photos", cid, date];
  const path = `/api/v1/classrooms/${cid}/class-photos`;
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const day = useQuery({ queryKey: key, enabled: !!cid, retry: false,
    queryFn: () => api<PhotoDay>(`${path}?taken_on=${date}`),
    refetchInterval: (q) => q.state.data?.items.some(p => p.status === "processing") ? 2500 : false });
  const upload = useMutation({ mutationFn: (files: File[]) => {
    const body = new FormData();
    files.forEach(file => body.append("files", file));
    return api(`${path}?taken_on=${date}`, { method: "POST", body });
  }, onSuccess: refresh });
  const assign = useMutation({ mutationFn: (v: { photo: string; face: string; child: string | null }) =>
    api(`/api/v1/class-photos/${v.photo}/faces/${v.face}`, { method: "PATCH", body: JSON.stringify({ child_id: v.child }) }), onSuccess: refresh });
  const publish = useMutation({ mutationFn: (ids: string[]) => api(`${path}/publish?taken_on=${date}`, { method: "POST", body: JSON.stringify({ photo_ids: ids }) }), onSuccess: refresh });
  return { day, upload, assign, publish };
}
