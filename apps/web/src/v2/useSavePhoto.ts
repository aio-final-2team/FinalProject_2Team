import { useCallback, useEffect, useRef, useState } from "react";
import { savePhoto } from "./savePhoto";

/** 크게 보기의 [사진 저장]. 보호자·선생님 화면이 같이 쓴다. 다른 사진으로 넘기면(photo가 바뀌면) 앞 사진의 안내를 지운다 */
export function useSavePhoto(photo: string | undefined) {
  const [said, setSaid] = useState<"busy" | "saved" | "failed" | null>(null);
  const now = useRef(photo);
  useEffect(() => { now.current = photo; setSaid(null); }, [photo]);
  const save = useCallback(async (url: string, name: string) => {
    const mine = now.current;
    const say = (v: typeof said) => { if (now.current === mine) setSaid(v); };
    say("busy");
    try { say(await savePhoto(url, name) ? "saved" : null); }
    catch (e) { say((e as Error)?.name === "AbortError" ? null : "failed"); } /* 공유 창을 그냥 닫은 것은 실패가 아니다 */
  }, []);
  return { save, saving: said === "busy", saved: said === "saved", failed: said === "failed" };
}

export const SAVED = "사진첩에 저장했어요.";
export const SAVE_FAILED = "사진을 저장하지 못했어요. 다시 눌러 주세요.";
