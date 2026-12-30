import { Capacitor } from "@capacitor/core";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useLocation, useMatch, useMatches } from "react-router";
import { getToken } from "@/api/client";

/** 라우터의 화면 번호만 보낸다. 경로 인자, 검색어, 조회 키는 보내지 않는다. */
export function useScreenEntry(blocked: boolean) {
  const { key } = useLocation();
  const route = useMatches().at(-1)?.id;
  const overview = !!useMatch("/director/overview");
  const cache = useQueryClient().getQueryCache();
  useEffect(() => {
    if (!route || !getToken()) return;
    // 화면을 그린 다음 첫 조회들만 기다린다. 자동 갱신을 첫 진입으로 세지 않는다.
    let unsubscribe: (() => void) | undefined;
    const timer = window.setTimeout(() => {
      const first = cache.findAll({ type: "active" }).filter(q => !overview || q.queryKey[0] === "overview");
      function report() {
        if (!blocked && first.some(q => q.state.fetchStatus !== "idle")) return;
        unsubscribe?.();
        const token = getToken();
        if (!token) return;
        const failed = blocked || first.some(q => q.state.status === "error");
        void fetch((import.meta.env.VITE_API_BASE_URL ?? "") + "/api/v1/telemetry/screens", {
          method: "POST",
          headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
          body: JSON.stringify({ platform: Capacitor.isNativePlatform() ? "app" : "web",
            route_kind: route?.split("-").slice(1).map(Number) /* 맨 앞은 모든 화면을 감싼 겹(DraftLeaveGuard)이라 뺀다 */, failed, overview }),
        }).catch(() => {});
      }
      unsubscribe = cache.subscribe(report);
      report();
    }, 0);
    return () => {
      window.clearTimeout(timer);
      unsubscribe?.();
    };
  }, [key, route, overview, blocked, cache]);
}
