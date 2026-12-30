import { api } from "@/api/client";
import { useEffect } from "react";
import { useSearchParams } from "react-router";
import type { Notification } from "@/api/notifications";

/** 폰 알림을 눌러 들어오면 주소에 `?push=알림번호`가 붙는다. 목록을 새로 받아 그 알림을 찾아 목록에서 누른 것과 똑같이 연다. 첫 50건에 없으면 해당 알림을 직접 읽는다 */
export function usePushOpen(list: { refetch: () => Promise<{ data?: { items: Notification[] } }> }, open: (n: Notification) => void) {
  const [params, setParams] = useSearchParams();
  const id = params.get("push");
  useEffect(() => {
    if (!id) return;
    let live = true;
    void list.refetch().then((r) => {
      if (!live) return;
      setParams({}, { replace: true });
      const n = r.data?.items.find((x) => String(x.id) === id);
      if (n) open(n);
      else void api<{ notification: Notification }>(`/api/v1/notifications/${encodeURIComponent(id)}/read`, { method: "POST" })
        .then((hit) => { if (live) open(hit.notification); })
        .catch(() => { if (live) open({ id: Number(id), read_at: "read", target: { kind: "unavailable" } } as Notification); });
    });
    return () => { live = false; };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
}
