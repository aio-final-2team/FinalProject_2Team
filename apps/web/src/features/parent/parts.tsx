import { Link, type LinkProps } from "react-router";

/** 주 버튼 모양의 링크 (디자인 시스템 7.1: 높이 52, 모서리 8, 브랜드 블루 채움) */
export function PrimaryLink(props: LinkProps) {
  return <Link {...props} className="flex h-[52px] w-full items-center justify-center rounded-md bg-brand-fill text-body font-semibold text-on-brand active:scale-[.97]" />;
}

/**
 * 요청 상태 글자 색 (디자인 시스템 1.4·7.2: 바탕 없이 색 글자만).
 * 학부모가 할 일 = 블루, 답 왔음·확인 완료 = 라벤더, 완료 = 민트, 그 밖의 기다림 = 회색.
 */
export function statusTone(status: string, type?: string) {
  if (status === "needs_info") return "text-accent";
  if (status === "completed") return "text-ok";
  if (status === "approved" || status === "sent_or_booked") return "text-lav";
  /* 투약·귀가의 assigned는 '선생님 확인 완료'라 라벤더, 문의·상담·민원의 assigned는 '선생님께 전달됨'(기다림) */
  if (status === "assigned" && (type === "medication" || type === "pickup")) return "text-lav";
  return "text-ink2";
}

/** 끝난 요청(완료·처리할 수 없음·취소) */
export const isClosed = (status: string) => status === "completed" || status === "rejected";
