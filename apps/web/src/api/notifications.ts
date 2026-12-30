import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";

/** API 11(3.11) 알림 목록·읽음. 알림장 알림은 subject_type = daily_note */
export type Notification = {
  target?: { kind: "unavailable" | "request" | "care" | "card" | "consultation" | "daily_note" | "class_meetup" | "org_post" | "join_requests"; id?: string | null; child_id?: string | null; classroom_id?: string | null; note_date?: string | null } | null;
  id: number;
  kind: string;
  title: string;
  body: string | null;
  request_id: string | null;
  subject_type: string | null;
  subject_id: string | null;
  read_at: string | null;
  deliver_after: string;
  /** 어느 아이 소식인지(앱 안 목록에만 있고 폰 푸시 글에는 없다) */
  child_name?: string | null;
  /** 요청에 매인 알림이면 그 종류와 보호자 글 첫 줄(앱 안 목록에만 있다) */
  request_type?: string | null;
  request_title?: string | null;
  /** 정리하지 못한 사진의 활동 날짜(class_photo_failed 목록에만 있다) */
  photo_date?: string | null;
};

export const useNotifications = () =>
  useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<{ items: Notification[]; total: number }>("/api/v1/notifications?size=50"),
    refetchInterval: 20_000,
    refetchOnMount: "always",
    refetchOnWindowFocus: "always",
  });

export function useReadNotification() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api<{ notification: Notification }>(`/api/v1/notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
}

/** 같은 알림을 다시 받아도 한 번만 보여요. 별개 알림은 내용이 같아도 각각 읽어요. */
export const distinctNotifications = (items: Notification[]) => [...new Map(items.map((n) => [n.id, n])).values()];
