import { setTheme, useTheme } from "@/app/theme";

/** 전체 > 화면 모드(12/18 성주: 다크 모드 전환은 전체 설정에). 앱 공통 테마(theme.ts)를 그대로 쓴다 */
export function ThemeRow() {
  const { theme } = useTheme();
  return (
    <div className="li" style={{ cursor: "default" }}>
      <span className="ibx">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" /></svg>
      </span>
      <div className="f1"><p className="t" style={{ fontSize: 15 }}>화면 모드</p></div>
      <div className="seg" role="radiogroup" aria-label="화면 모드" style={{ width: 132 }}>
        {(["light", "dark"] as const).map((t) => (
          <button key={t} type="button" role="radio" aria-checked={theme === t} className={theme === t ? "on" : ""} onClick={() => setTheme(t)}>{t === "light" ? "라이트" : "다크"}</button>
        ))}
      </div>
    </div>
  );
}
