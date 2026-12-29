import type { Notification } from "@/api/notifications";

export type AlertLine = { n: Notification; unread: boolean; times?: string[] };

/** 버스 도착만 한 줄로 묶는다. 나머지는 글이 같아도 알림 한 건이 한 줄이다(각각 읽고, 각각 자기 아이에게 간다). */
export function groupParentAlerts(items: Notification[]): AlertLine[] {
  const out: AlertLine[] = [];
  let busLine: AlertLine | undefined;
  for (const n of items) {
    if (n.kind === "bus_arriving") {
      if (!busLine) { busLine = { n, unread: !n.read_at, times: [] }; out.push(busLine); }
      busLine.times!.push(new Date(n.deliver_after).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }));
      if (!n.read_at) busLine.unread = true;
      continue;
    }
    out.push({ n, unread: !n.read_at });
  }
  return out;
}
