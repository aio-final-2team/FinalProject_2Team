import { AuthPhoto } from "./AuthPhoto";

/** 알림장 사진 한 장. 서버 사진(/api/...)은 로그인 토큰으로, 가상 사진처럼 바깥 주소(https)는 그대로 보여 준다 */
export function NotePhotoImg({ url, alt, className = "" }: { url: string; alt: string; className?: string }) {
  if (/^https?:/.test(url)) return <img src={url} alt={alt} loading="lazy" draggable={false} className={`object-cover ${className}`} />;
  return <AuthPhoto photo={{ file_url: url }} alt={alt} className={className} />;
}
