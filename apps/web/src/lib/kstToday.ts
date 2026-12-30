import { useEffect, useState } from "react";
import { kstDate } from "@/api/staff";

const KST_OFFSET_MS = 9 * 3_600_000;
const DAY_MS = 86_400_000;

/** 다음 한국 시간 자정(00:00 KST)까지 남은 밀리초. 타이머 오차로 자정 직전에 깨어나지 않게 1초 여유를 둔다 */
export function msUntilKstMidnight(now = Date.now()): number {
  const kstMs = now + KST_OFFSET_MS;
  const elapsed = ((kstMs % DAY_MS) + DAY_MS) % DAY_MS;
  return DAY_MS - elapsed + 1_000;
}

/** 한국 시간 날짜(YYYY-MM-DD). 자정이 지나거나 앱으로 돌아왔을 때 날짜가 바뀌면 다시 그린다 */
export function useKstToday(): string {
  const [day, setDay] = useState(() => kstDate(0));
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const sync = () => {
      const next = kstDate(0);
      setDay((prev) => (prev === next ? prev : next));
    };
    const arm = () => {
      if (timer !== undefined) clearTimeout(timer);
      timer = setTimeout(() => { sync(); arm(); }, msUntilKstMidnight());
    };
    const onResume = () => {
      if (typeof document === "undefined" || document.visibilityState === "visible") {
        sync();
        arm();
      }
    };
    arm();
    if (typeof document !== "undefined") document.addEventListener("visibilitychange", onResume);
    if (typeof window !== "undefined") window.addEventListener("focus", onResume);
    return () => {
      if (timer !== undefined) clearTimeout(timer);
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onResume);
      if (typeof window !== "undefined") window.removeEventListener("focus", onResume);
    };
  }, []);
  return day;
}
