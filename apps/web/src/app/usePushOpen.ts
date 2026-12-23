import { useEffect } from "react";
import { useSearchParams } from "react-router";
import type { Notification } from "@/api/notifications";

/** 폰 알림을 눌러 들어오면 주소에 `?push=알림번호`가 붙는다. 목록을 새로 받아 그 알림을 찾아 목록에서 누른 것과 똑같이 연다. 못 찾으면 목록에 머문다 */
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
    });
    return () => { live = false; };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
}
