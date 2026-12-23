import { Suspense, lazy, useEffect } from "react";
import meta from "./screens/meta.json";
import "./v2.css";

/**
 * 기존 선생님 틀(StaffLayout: 유치온 로고·왼쪽 메뉴·아래 탭 바) 안에 캔버스 v2 화면 하나를 넣는다.
 * 캔버스의 아래 탭은 그리지 않는다(틀의 탭 바를 쓴다). 내용은 아직 가짜, 데이터 연결은 다음 단계.
 */
type Meta = Record<string, { cls: string }>;
const files = import.meta.glob("./screens/V2T*.tsx");
const cache: Record<string, React.LazyExoticComponent<React.ComponentType>> = {};
const load = (name: string) =>
  (cache[name] ??= lazy(files[`./screens/${name}.tsx`] as () => Promise<{ default: React.ComponentType }>));

/** v2 화면이 떠 있는 동안 html에 v2-on을 단다(아래 탭 막대 등 v2 전용 규칙). 다크는 v2.css 다크 색으로 따른다 */
function useV2On() {
  useEffect(() => {
    document.documentElement.classList.add("v2-on");
    return () => document.documentElement.classList.remove("v2-on");
  }, []);
}

/** 캔버스에 없는 화면(오늘 케어·보낸 알림장 등)을 같은 v2 틀에 넣을 때 */
export function V2Frame({ children, cls = "scr" }: { children: React.ReactNode; cls?: string }) {
  useV2On();
  return (
    <div className="v2 v2-in">
      <div className={cls}>{children}</div>
    </div>
  );
}

export function V2Screen({ name }: { name: string }) {
  const Screen = load(name);
  useV2On();
  return (
    <div className="v2 v2-in">
      <div className={(meta as Meta)[name]?.cls ?? "scr"}>
        <Suspense fallback={<main className="main" />}>
          <Screen />
        </Suspense>
      </div>
    </div>
  );
}
