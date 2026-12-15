/** 개발·일반 화면에서는 선택 기능을 보여 주고, 발표 빌드에서만 false로 가린다. */
export const SHOW_OPTIONAL_FEATURES = import.meta.env.VITE_OPTIONAL_FEATURES !== "false";

/**
 * 시연영상 녹화용(12/07). 주소에 ?rec=1을 한 번 붙이면 이 탭에서는 다크 모드 버튼·QA 버튼처럼 화면에 떠 있는 개발용 요소를 숨긴다.
 * ?rec=0이면 다시 보인다. 팀 기본 동작은 바꾸지 않는다.
 */
export const RECORDING = (() => {
  try {
    const v = new URLSearchParams(window.location.search).get("rec");
    if (v === "1") sessionStorage.setItem("yuchion.rec", "1");
    if (v === "0") sessionStorage.removeItem("yuchion.rec");
    return sessionStorage.getItem("yuchion.rec") === "1";
  } catch {
    return false;
  }
})();
