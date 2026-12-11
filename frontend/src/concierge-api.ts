export const requestLabels: Record<string, string> = { water: '물 필요', towel: '수건 필요', help: '도움 필요' };
export interface ConciergeRequest { id: string; room: string; kind: string; created_at: string }
export async function conciergeApi<T>(path = '', body?: object): Promise<T> {
  const response = await fetch(`/api/v1/concierge/requests${path}`, {
    method: body ? 'POST' : 'GET', headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
    signal: AbortSignal.timeout(8000),
  });
  if (response.status === 401) { location.replace('/auth/login'); throw new Error('로그인이 필요합니다.'); }
  if (!response.ok) throw new Error('요청을 처리하지 못했습니다. 연결 상태를 확인하고 다시 시도해 주세요.');
  return (await response.json()).data;
}
