/** v2 화면에서 쓰는 선 아이콘(캔버스와 같은 lucide 모양) */
const P = { width: 18, height: 18, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };
export const Chev = () => <svg {...P}><path d="m9 18 6-6-6-6" /></svg>;
export const Back = () => <svg {...P} width={24} height={24} strokeWidth={2.4}><path d="m15 18-6-6 6-6" /></svg>;
export const Pill = () => <svg {...P}><path d="m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7Z" /><path d="m8.5 8.5 7 7" /></svg>;
export const Door = () => <svg {...P}><path d="M13 4h3a2 2 0 0 1 2 2v14" /><path d="M2 20h3" /><path d="M13 20h9" /><path d="M10 12v.01" /><path d="M13 4.56v16.157a.5.5 0 0 1-.606.489l-7-1.556A1 1 0 0 1 5 18.67V5.33a1 1 0 0 1 .394-.796l7-3.5A.5.5 0 0 1 13 1.5" /></svg>;
export const Video = () => <svg {...P}><path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5" /><rect x="2" y="6" width="14" height="12" rx="2" /></svg>;
export const Check = () => <svg {...P}><path d="M20 6 9 17l-5-5" /></svg>;
export const Send = () => <svg {...P}><path d="m5 12 7-7 7 7" /><path d="M12 19V5" /></svg>;
