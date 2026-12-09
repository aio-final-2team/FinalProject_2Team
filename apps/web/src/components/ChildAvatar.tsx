import { usePhotoUrl } from "@/api/feed";

/** 서버가 아이 정보에 붙여 주는 프로필 사진. 없으면 이름 끝 글자를 보여 준다 */
export type ProfilePhoto = { file_url: string } | null | undefined;

type Look = { name: string; size: number; tone: "fill" | "tint"; textClass: string; rounded: string; chars: 1 | 2 };

function Initial({ name, size, tone, textClass, rounded, chars }: Look) {
  return (
    <span aria-hidden style={{ width: size, height: size }} className={`grid shrink-0 place-items-center font-bold ${rounded} ${textClass} ${tone === "tint" ? "bg-tint text-accent-ink" : "bg-fill"}`}>
      {name.slice(-chars)}
    </span>
  );
}

function PhotoAvatar({ url, ...look }: Look & { url: string }) {
  const q = usePhotoUrl(url);
  if (q.data) return <img src={q.data} alt={`${look.name} 프로필 사진`} draggable={false} style={{ width: look.size, height: look.size }} className={`shrink-0 object-cover ${look.rounded}`} />;
  if (q.isLoading) return <span aria-busy="true" style={{ width: look.size, height: look.size }} className={`skel shrink-0 ${look.rounded}`} />;
  return <Initial {...look} />; /* 사진을 못 받으면 글자로 돌아간다 */
}

/**
 * 아이 동그라미 (관찰 기록·알림장 목록·우리 아이·동의 현황). 서버가 준 프로필 사진(API 75)이 있으면 사진을, 없으면 이름 끝 글자를 보여 준다.
 * 받는 동안은 흐린 칸이다. 선생님 화면은 네모 + 이름 두 글자(TeacherAvatar, 12/07 통일)
 */
export function ChildAvatar({ name, photo, size = 40, tone = "fill", textClass = "text-callout", rounded = "rounded-full", chars = 1 }: { name: string; photo?: ProfilePhoto; size?: number; tone?: "fill" | "tint"; textClass?: string; rounded?: string; chars?: 1 | 2 }) {
  const look: Look = { name, size, tone, textClass, rounded, chars };
  return photo?.file_url ? <PhotoAvatar url={photo.file_url} {...look} /> : <Initial {...look} />;
}

/** 선생님 화면 아이 이름표: 네모(모서리 8) + 이름 두 글자, 회색 바탕 (12/07 공통 부품 확정표 7) */
export function TeacherAvatar({ name, photo, size = 40, tone = "fill" }: { name: string; photo?: ProfilePhoto; size?: number; tone?: "fill" | "tint" }) {
  return <ChildAvatar name={name} photo={photo} size={size} tone={tone} rounded="rounded-[8px]" chars={2} textClass={size >= 40 ? "text-footnote" : "text-caption"} />;
}
