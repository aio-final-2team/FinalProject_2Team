import type { Notification } from "@/api/notifications";

export type AlertLine = { n: Notification; unread: boolean; times?: string[] };

/** 버스 도착은 한 줄로 묶고, 알림장 정정은 각 판을 따로 남긴다. */
export function groupParentAlerts(items: Notification[]): AlertLine[] {
  const out: AlertLine[] = [];
  let busLine: AlertLine | undefined;
  for (const n of items) {
    if (n.kind === "bus_arriving") {
      if (!busLine) { busLine = { n, unread: !n.read_at, times: [] }; out.push(busLine); }
      busLine.times!.push(new Date(n.deliver_after).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }));
      if (!n.read_at) busLine.unread = true;
      continue;
    }
    const last = out[out.length - 1];
    if (n.kind !== "note_corrected" && last && !last.times && !n.request_id && last.n.kind === n.kind && last.n.title === n.title && (last.n.body ?? "") === (n.body ?? "") && last.n.child_name === n.child_name) {
      if (!n.read_at) last.unread = true;
      continue;
    }
    out.push({ n, unread: !n.read_at });
  }
  return out;
}
