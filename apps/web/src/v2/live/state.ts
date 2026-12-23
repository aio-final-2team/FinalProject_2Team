import { useSyncExternalStore } from "react";

/** 목데이터 화면끼리 공유하는 작은 상태(새로고침하면 처음으로). 서버에는 아무것도 보내지 않는다 */
type State = { medDoneAt: string | null; pickDoneAt: string | null; medRejected: boolean; pickRejected: boolean };
let state: State = { medDoneAt: null, pickDoneAt: null, medRejected: false, pickRejected: false };
const subs = new Set<() => void>();
export const setLive = (patch: Partial<State>) => {
  state = { ...state, ...patch };
  subs.forEach((f) => f());
};
export const useLive = () =>
  useSyncExternalStore(
    (f) => {
      subs.add(f);
      return () => {
        subs.delete(f);
      };
    },
    () => state,
  );
/** 캔버스 홈과 같은 시각(11:50)을 '지금'으로 본다 */
export const NOW = "11:50";
