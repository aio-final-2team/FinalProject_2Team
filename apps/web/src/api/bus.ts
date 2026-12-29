import { api } from "./client";

/** 운행 순서대로 놓은 정류장 하나(API 보호자 통학버스). 도착했으면 estimated_arrival_at도 도착 시각이에요. */
export type BusLineStop = { name: string; arrived_at: string | null; estimated_arrival_at: string | null; mine: boolean };

export type BusActive = {
  running: true;
  remaining_stop_count: number;
  estimated_arrival_at: string | null;
  last_position_at: string | null;
  status: "awaiting_position" | "running" | "arrived" | "stale";
  direction: "inbound" | "outbound";
  stops: BusLineStop[];
  /** 정류장 번호(0부터)로 센 자리. 1.4 = 둘째와 셋째 정류장 사이 40%. 위치를 아직 못 받았으면 null */
  progress: number | null;
};

/** 운행 중이 아니면 다음에 탈 운행의 정류장 이름과 우리 정류장만. 타는 노선이 없으면 빈 목록 */
export type BusState = { running: false; stops: Pick<BusLineStop, "name" | "mine">[] } | BusActive;

export const BUS_POLL_MS = { running: 10_000, idle: 30_000 };
export const busPollInterval = (query: { state: { data?: BusState } }) =>
  query.state.data?.running ? BUS_POLL_MS.running : BUS_POLL_MS.idle;

export const childBus = (childId: string) => api<BusState>(`/api/v1/children/${childId}/bus`);

/** 다음 정류장에 도착 표시가 나기 전에는 그 정류장 바로 앞에서 멈춰 그려요. */
const BEFORE_STOP = 0.99;

/**
 * 서버가 마지막으로 받은 자리(progress, last_position_at)에서 다음 정류장 예정 시각까지 고르게 움직였다고 보고
 * 지금 자리를 짐작해요. 서버 위치가 1분마다 와도 줄 위 버스가 뚝뚝 끊기지 않게 하려는 값이에요.
 * 예정 시각을 넘겨도 도착 표시가 없으면 다음 정류장을 지나치지 않고, 받은 자리보다 뒤로 가지 않아요.
 */
export function busProgressNow(bus: Pick<BusActive, "progress" | "last_position_at" | "stops">, now = Date.now()): number | null {
  const { progress, last_position_at, stops } = bus;
  if (progress == null) return null;
  const at = Math.floor(progress);
  const next = stops[at + 1];
  if (!next || next.arrived_at || !next.estimated_arrival_at || !last_position_at) return progress;
  const from = Date.parse(last_position_at), to = Date.parse(next.estimated_arrival_at);
  if (!(to > from)) return Math.max(progress, at + BEFORE_STOP);
  const share = Math.min(Math.max((now - from) / (to - from), 0), 1);
  return Math.max(progress, Math.min(progress + (at + 1 - progress) * share, at + BEFORE_STOP));
}
