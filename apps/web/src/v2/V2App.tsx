import { Suspense, lazy, useEffect, useMemo } from "react";
import { Navigate, useParams } from "react-router";
import meta from "./screens/meta.json";
import { Tabs } from "./Tabs";
import "./v2.css";

/**
 * 12/18 성주: "추천안으로해줘 지금은 머지된거에서 계속 섞이네"
 * 캔버스 v2 선생님 화면을 기존 앱과 섞지 않고 /t2 아래에 새 뼈대로 세운다.
 * 1단계: 캔버스 아트보드 22장을 그대로(가짜 내용) 옮기고 탭·링크로 오가게 한다. 데이터 연결은 다음 단계.
 */
type Meta = Record<string, { tabs: boolean; tab: string | null; cls: string; title: string }>;
const M = meta as Meta;
const files = import.meta.glob("./screens/V2T*.tsx");
const screens = Object.fromEntries(
  Object.entries(files).map(([path, load]) => [path.replace("./screens/", "").replace(".tsx", ""), lazy(load as () => Promise<{ default: React.ComponentType }>)]),
);

export function V2App() {
  const { screen = "V2T01Busy" } = useParams();
  const Screen = useMemo(() => screens[screen], [screen]);
  const m = M[screen];
  /* 캔버스에 없는 앱 공용 다크 모드 버튼은 /t2에서 가린다(v2.css의 html.v2-on 규칙) */
  useEffect(() => {
    document.documentElement.classList.add("v2-on");
    return () => document.documentElement.classList.remove("v2-on");
  }, []);
  if (!Screen || !m) return <Navigate to="/t2/V2T01Busy" replace />;
  return (
    <div className="v2">
      <Tabs tab={m.tab} side />
      <div className={m.cls}>
        <Suspense fallback={<main className="main" />}>
          <Screen />
        </Suspense>
        {m.tabs && <Tabs tab={m.tab} />}
      </div>
    </div>
  );
}
