export interface RobotInfo { id: string; name: string }
export interface RobotHealth { online: boolean; reason?: string; detail?: unknown }
export interface RobotTaskResult { success?: boolean; message?: string; images?: string[]; [key: string]: unknown }

// 로봇 이동은 몇 분이 걸릴 수 있다. 백엔드 프록시(190초)보다 여유를 둔다.
const TASK_TIMEOUT = 200_000;

async function request<T>(path: string, body?: object, timeoutMs = 15_000): Promise<T> {
  const response = await fetch(`/api/v1/robot${path}`, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (response.status === 401) { location.replace('/auth/login'); throw new Error('로그인이 필요합니다.'); }
  if (!response.ok) {
    const message = await response.json().then(json => json?.error?.message).catch(() => '');
    throw new Error(message || '로봇 요청을 처리하지 못했어요. 잠시 후 다시 시도해 주세요.');
  }
  const json = await response.json();
  return json.data as T;
}

export const robotApi = {
  list: () => request<RobotInfo[]>('/robots'),
  health: (id: string) => request<RobotHealth>(`/robots/${encodeURIComponent(id)}/health`),
  task: (id: string, instruction: string) =>
    request<RobotTaskResult>(`/robots/${encodeURIComponent(id)}/task`, { instruction }, TASK_TIMEOUT),
};
