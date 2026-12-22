import { AGENT } from "@/domain/agentNames";
import { ScreenTop } from "@/components/ScreenTop";
import { Navigate, useParams } from "react-router";
import { StateView } from "@/components/StateView";

/** 서버 API가 아직 없는 선생님 기능. 화면 틀만 두고 '준비 중'으로 구분한다 (API 문서 v0.8의 '제안' 항목). */
export const SOON = {
  photos: { title: "사진 정리", icon: "ai", sub: `${AGENT.photo}가 알림장에 붙일 사진을 정리해요`, note: "사진 정리는 준비 중이에요. 열리면 알려 드릴게요." },
} as const;
export type SoonKey = keyof typeof SOON;

export function SoonPage() {
  const { key } = useParams();
  if (!key || !(key in SOON)) return <Navigate to="/teacher/home" replace />;
  const s = SOON[key as SoonKey];
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: "/teacher/home", label: "홈" }} title={s.title} sub={s.sub} />
      <div className="mt-6 grid place-items-center">
        <StateView kind="empty" audience="staff" title="준비 중이에요" sub={s.note} />
      </div>
    </div>
  );
}
