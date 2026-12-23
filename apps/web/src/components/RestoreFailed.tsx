import { ApiError, isServerDown } from "@/api/client";
import { StateView } from "./StateView";

/** 앱을 켤 때 로그인을 이어 오지 못한 화면. 로그인이 풀린 것이 아니라 연결만 안 된 상태다 */
export function RestoreFailed({ error, retrying, onRetry, onOther }: { error: unknown; retrying: boolean; onRetry: () => void; onOther: () => void }) {
  const server = error instanceof ApiError || isServerDown(error);
  return (
    <div className="grid min-h-dvh place-items-center bg-g px-4">
      <div className="w-full">
        <StateView
          kind="error"
          variant={server ? "server" : "offline"}
          audience="staff"
          title={server ? "서버가 잠시 응답하지 않아요" : "인터넷 연결을 확인해 주세요"}
          sub={"로그인은 그대로 있어요.\n연결되면 저절로 이어져요"}
          action={{ label: retrying ? "다시 연결하는 중…" : "다시 시도", run: onRetry, primary: true }}
        />
        {/* 다시 연결하는 동안 누르면 앞 계정의 응답이 새 로그인을 덮을 수 있어 잠근다 */}
        <button type="button" disabled={retrying} onClick={onOther} className="mx-auto block h-11 px-4 text-callout font-semibold text-accent disabled:text-ink3">다른 계정으로 로그인</button>
      </div>
    </div>
  );
}
