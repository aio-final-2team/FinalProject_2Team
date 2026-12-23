import type { Notification } from "@/api/notifications";

export function photoDate(value: string | null, today: string): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return today;
  const [year, month, day] = value.split("-").map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (parsed.getUTCFullYear() !== year || parsed.getUTCMonth() !== month - 1 || parsed.getUTCDate() !== day || value > today) return today;
  return value;
}

export function failedPhotoPath(n: Pick<Notification, "body" | "deliver_after">): string {
  const match = n.body?.match(/^(\d{1,2})월 (\d{1,2})일 사진/);
  if (!match) return "/teacher/photos";
  const delivered = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date(n.deliver_after));
  let year = Number(delivered.slice(0, 4));
  const date = `${year}-${String(Number(match[1])).padStart(2, "0")}-${String(Number(match[2])).padStart(2, "0")}`;
  if (date > delivered) year -= 1;
  const value = `${year}-${date.slice(5)}`;
  if (photoDate(value, delivered) !== value) return "/teacher/photos";
  return `/teacher/photos?date=${value}`;
}
