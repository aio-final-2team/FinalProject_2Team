/* 학부모 v2 큰 안내 칸(12/23 성주: 오류·빈 화면 같은 큰 안내에는 버디를 쓴다. 버튼 옆 짧은 오류 한 줄에는 넣지 않는다).
   못 불러옴 = 미안한 표정(sorry), 비어 있음 = 안내 표정(guide). 버디는 둥둥 떠다니고, 움직임 줄이기 설정이면 멈춘다.
   그림만으로 판단하지 않게 같은 상황을 글로도 말한다(제목·설명은 그대로). */
import type { ReactNode } from "react";
import { Buddy } from "@/components/Brand";

export function BState({ face = "guide", children }: { face?: "sorry" | "guide"; children: ReactNode }) {
  return (
    <div className="card bstate">
      <span className="bstate-b" aria-hidden><Buddy face={face} className="bstate-img" /></span>
      {children}
    </div>
  );
}
