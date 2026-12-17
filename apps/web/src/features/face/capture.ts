/** 시안의 판정값. 사진·랜드마크는 이 상태에 보관하지 않아요. */
export type Point = { x: number; y: number };
export type Target = { bin: number; level: number };
export const slotOf = (x: number, y: number): Target | null => {
  const mag = Math.hypot(x, y);
  return Number.isFinite(mag) && mag >= .12 && mag <= .7
    ? { bin: Math.round((Math.atan2(-y, x) * 180 / Math.PI + 360) % 360 / 30) % 12, level: mag < .25 ? 0 : 1 } : null;
};
export const slotKey = ({ bin, level }: Target) => `${bin}-${level ? "large" : "small"}`;
export function pose(lm: Point[]) {
  const xs = lm.map(p => p.x), ys = lm.map(p => p.y);
  return { yaw: ((lm[234].x + lm[454].x) / 2 - lm[1].x) / Math.abs(lm[234].x - lm[454].x),
    pitch: (lm[1].y - (lm[10].y + lm[152].y) / 2) / Math.abs(lm[152].y - lm[10].y),
    box: { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) } };
}
export type Frame = { message: string; x: number; y: number; fill: number; target?: Target; shot?: string; box?: ReturnType<typeof pose>["box"] };
const names = ["오른쪽", "오른쪽 위", "오른쪽 위", "위", "왼쪽 위", "왼쪽 위", "왼쪽", "왼쪽 아래", "왼쪽 아래", "아래", "오른쪽 아래", "오른쪽 아래"];
export const directionName = (i: number) => names[i];
export class Capture {
  centers = 0; slots = new Set<string>();
  base: Point | null = null; frames: Point[] = []; lastShot = 0;
  hold = { key: "", ms: 0, x: 0, y: 0, at: 0 };
  get count() { return this.centers + this.slots.size; }
  step(faces: Point[][], width: number, now: number): Frame {
    const wait = (message: string): Frame => { this.hold.at = 0; this.hold.ms = 0; this.frames = []; return { message, x: 0, y: 0, fill: 0 }; };
    if (faces.length !== 1) return wait(faces.length ? "한 사람만 화면에 나오게 해요" : "얼굴이 안 보여요");
    const p = pose(faces[0]), size = p.box.x1 - p.box.x0;
    if (!Number.isFinite(p.yaw + p.pitch)) return wait("얼굴이 안 보여요");
    if (size * width < 140) return wait("조금 더 가까이 와요");
    if (size > .85) return wait("조금만 멀리 가요");
    const x = p.yaw - (this.base?.x ?? 0), y = (p.pitch - (this.base?.y ?? 0)) * 2;
    const frame: Frame = { message: "화면을 똑바로 봐요", x, y, fill: 0, box: p.box };
    if (this.centers < 6) {
      const frontal = this.base ? Math.hypot(x, y) < .072 : Math.abs(p.yaw) < .06;
      if (frontal) this.frames.push({ x: p.yaw, y: p.pitch }); else this.frames = [];
      if (!this.base && this.frames.length >= 10) this.base = { x: this.frames.reduce((s, p) => s + p.x, 0) / this.frames.length, y: this.frames.reduce((s, p) => s + p.y, 0) / this.frames.length };
      if (this.base && frontal && now - this.lastShot >= 250) {
        frame.x = p.yaw - this.base.x; frame.y = (p.pitch - this.base.y) * 2;
        frame.shot = "center"; this.centers++; this.lastShot = now;
      }
      return frame;
    }
    const cur = slotOf(x, y), key = cur ? slotKey(cur) : "", h = this.hold, dt = now - h.at;
    const stable = h.at > 0 && dt > 0 && dt < 1000 && Math.hypot(x - h.x, y - h.y) / (dt / 1000) < 1.5;
    this.hold = { key, x, y, at: now, ms: stable && key === h.key ? h.ms + dt : 0 };
    if (cur && !this.slots.has(key)) {
      frame.fill = Math.min(this.hold.ms / 120, 1);
      if (this.hold.ms >= 120) { this.slots.add(key); frame.shot = key; }
    }
    const empty = Array.from({ length: 24 }, (_, i) => ({ bin: Math.floor(i / 2), level: i % 2 })).filter(t => !this.slots.has(slotKey(t)));
    const angle = (Math.atan2(-y, x) * 180 / Math.PI + 360) % 360;
    const gap = (t: Target) => Math.min(Math.abs(angle - t.bin * 30), 360 - Math.abs(angle - t.bin * 30));
    if (Math.hypot(x, y) >= .072) empty.sort((a, b) => gap(a) - gap(b) || a.level - b.level);
    frame.target = empty[0];
    if (frame.target) {
      const { bin, level } = frame.target, name = directionName(bin);
      const particle = name.endsWith("쪽") ? "을" : "를", ro = name.endsWith("쪽") ? "으로" : "로";
      frame.message = level && this.slots.has(`${bin}-small`) ? `${name}${ro} 더 크게 돌려요` : `별을 따라 ${name}${particle} 봐요`;
    }
    return frame;
  }
}
