import type { Notification } from "@/api/notifications";

/** 알림함과 폰 알림은 서버가 확인한 같은 대상을 열어요. */
export function notificationPath(n: Notification, role: "teacher" | "director" | "parent"): string | null {
  const t = n.target;
  if (!t) return null;
  const id = encodeURIComponent(t.id ?? "");
  switch (t.kind) {
    case "unavailable": return null;
    case "join_requests": return `/${role}/join-requests`;
    case "care": return role === "director" ? `/director/inbox/ai/${id}` : `/teacher/care?request=${id}`;
    case "card": return `/${role}/inbox/${id}`;
    case "request": return role === "parent" ? `/parent/requests/${id}` : `/${role}/inbox/ai/${id}`;
    case "consultation": return role === "parent" ? `/parent/consultations/${id}/room` : `/teacher/consults/${id}`;
    case "daily_note": return role === "parent" ? `/parent/notes/${t.note_date}` : `/teacher/notes?date=${t.note_date}&tab=notes`;
    case "class_meetup": return `/parent/feed?tab=meetup&meetup=${id}`;
    case "org_post": return `/${role}/feed?tab=org&post=${id}`;
  }
}
