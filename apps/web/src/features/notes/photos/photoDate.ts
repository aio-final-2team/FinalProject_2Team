import type { Notification } from "@/api/notifications";

export function photoDate(value: string | null, today: string): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return today;
  const [year, month, day] = value.split("-").map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== day || value > today) return today;
  return value;
}

/** 정리하지 못한 사진이 있는 날. 서버가 준 날짜만 쓰고, 없거나 맞지 않으면 날짜 없이 연다 */
export function failedPhotoPath(n: Pick<Notification, "photo_date" | "deliver_after">): string {
  const delivered = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(n.deliver_after));
  return n.photo_date && photoDate(n.photo_date, delivered) === n.photo_date ? `/teacher/photos?date=${n.photo_date}` : "/teacher/photos";
}
