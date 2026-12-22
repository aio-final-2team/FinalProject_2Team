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
/** 후면은 보호자가 폰을 옮겨요. 폰이 오른쪽으로 가면 고개를 오른쪽으로 돌린 것과 같은 칸이 차고, 위아래는 반대예요(폰이 아래로 가면 '위' 칸). */
export const guideBin = (bin: number, rear: boolean) => rear ? (12 - bin) % 12 : bin;
/** 게이지(320×320)에서 별·점·고리를 그릴 자리. 후면은 폰을 옮길 방향이라 세로만 뒤집어요. */
export const ringPoint = (angle: number, radius: number, rear: boolean) => ({ x: 160 + Math.cos(angle) * radius, y: 160 - Math.sin(angle) * radius * (rear ? -1 : 1) });
export const centerMessage = (rear: boolean) => rear ? "아이 얼굴이 정면으로 보이게 폰을 들어요" : "화면을 똑바로 봐요";
export class Capture {
  rear: boolean;
  constructor(rear = false) { this.rear = rear; }
  centers = 0; slots = new Set<string>();
  base: Point | null = null; frames: Point[] = []; lastShot = 0;
  hold = { key: "", ms: 0, x: 0, y: 0, at: 0 };
  get count() { return this.centers + this.slots.size; }
  step(faces: Point[][], width: number, now: number): Frame {
    const wait = (message: string): Frame => { this.hold.at = 0; this.hold.ms = 0; this.frames = []; return { message, x: 0, y: 0, fill: 0 }; };
    if (faces.length !== 1) return wait(faces.length ? "한 사람만 화면에 나오게 해요" : "얼굴이 안 보여요");
    const p = pose(faces[0]), size = p.box.x1 - p.box.x0;
    if (!Number.isFinite(p.yaw + p.pitch)) return wait("얼굴이 안 보여요");
    if (size * width < 140) return wait(this.rear ? "폰을 조금 더 가까이 대요" : "조금 더 가까이 와요");
    if (size > .85) return wait(this.rear ? "폰을 조금만 멀리 해요" : "조금만 멀리 가요");
    const x = p.yaw - (this.base?.x ?? 0), y = (p.pitch - (this.base?.y ?? 0)) * 2;
    const frame: Frame = { message: centerMessage(this.rear), x, y, fill: 0, box: p.box };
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
      const { bin, level } = frame.target, name = directionName(guideBin(bin, this.rear)), more = level && this.slots.has(`${bin}-small`);
      const particle = name.endsWith("쪽") ? "을" : "를", ro = name.endsWith("쪽") ? "으로" : "로";
      frame.message = this.rear ? `폰을 ${name}${ro} ${more ? "더 많이 " : ""}옮겨요`
        : more ? `${name}${ro} 더 크게 돌려요` : `별을 따라 ${name}${particle} 봐요`;
    }
    return frame;
  }
}
