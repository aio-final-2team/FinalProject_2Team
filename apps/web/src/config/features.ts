/** 개발·일반 화면에서는 선택 기능을 보여 주고, 발표 빌드에서만 false로 가린다. */
export const SHOW_OPTIONAL_FEATURES = import.meta.env.VITE_OPTIONAL_FEATURES !== "false";
