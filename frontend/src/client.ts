import type { Capabilities, CommandResult, Connection, Device, DeviceId, Envelope, PublicError, SharedUi, Snapshot } from './types';

export type LinkState = 'connecting' | 'connected' | 'reconnecting';
export interface StoreState {
  uiValues: Record<string, unknown>; uiEnabled: boolean; uiReady: boolean;
  link: LinkState; devices: Device[]; connection: Connection;
  capabilities: Capabilities[]; commands: CommandResult[];
  resourceVersions: Record<string, number>; generation: number;
  serverId: string | null; revision: number; error: string | null;
}
const TERMINAL = new Set(['confirmed', 'failed', 'uncertain']);
const STORAGE = 'thinq-space.pending.v1';

export async function api<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try { response = await fetch(`/api/v1${path}`, { signal, headers: { Accept: 'application/json' } }); }
  catch (error) { if (signal?.aborted) throw error; throw new Error('서버에 연결할 수 없어요. 연결 상태를 확인해 주세요.'); }
  if (response.status === 401) { location.replace('/auth/login'); throw new Error('로그인이 필요합니다.'); }
  let json;
  try { json = await response.json(); }
  catch { throw new Error('서버 응답을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.'); }
  if (!response.ok) throw new Error(json.error?.message || '요청을 완료하지 못했어요. 잠시 후 다시 시도해 주세요.');
  if (!json || typeof json !== 'object' || !('data' in json)) throw new Error('기기 정보를 확인하지 못했어요. 잠시 후 다시 시도해 주세요.');
  return (json as Envelope<T>).data;
}

export function uuid(): string {
  // crypto.randomUUID is unavailable on many LAN HTTP origins.
  const bytes = new Uint8Array(16);
  if (globalThis.crypto?.getRandomValues) globalThis.crypto.getRandomValues(bytes);
  else for (let i = 0; i < 16; i++) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, v => v.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export class SpaceClient {
  private state: StoreState = {
    uiValues: {}, uiEnabled: false, uiReady: false,
    link: 'connecting', devices: [], connection: {}, capabilities: [], commands: [],
    resourceVersions: {}, generation: 0, serverId: null, revision: 0, error: null,
  };
  private listeners = new Set<() => void>();
  private socket: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private freshnessTimer: ReturnType<typeof setInterval> | null = null;
  private sessionTimer: ReturnType<typeof setInterval> | null = null;
  private attempts = 0;
  private stopped = false;
  private lastMessage = Date.now();
  private controller = new AbortController();
  private remembered = new Set<string>();
  private uiClientId = uuid();
  private uiPending: { id: string; changes: Record<string, unknown>; prefixes: string[] }[] = [];
  private applyUi(values: Record<string, unknown>, changes: Record<string, unknown>, prefixes: string[]) {
    return { ...Object.fromEntries(Object.entries(values).filter(([key]) => !prefixes.some(prefix => key.startsWith(prefix)))), ...changes };
  }
  patchUi(changes: Record<string, unknown>, prefixes: string[] = []) {
    const values = this.applyUi(this.state.uiValues, changes, prefixes);
    if (JSON.stringify(values) === JSON.stringify(this.state.uiValues)) return;
    const id = uuid();
    const connected = this.state.uiEnabled && this.state.link === 'connected' && this.socket?.readyState === WebSocket.OPEN;
    if (connected) this.uiPending.push({ id, changes, prefixes });
    this.update({ uiValues: values });
    // Offline screen edits are temporary; never replay clicks or device commands after reconnect.
    if (connected) {
      try { this.socket!.send(JSON.stringify({ type: 'ui.patch', client_id: this.uiClientId, mutation_id: id, changes, remove_prefixes: prefixes })); }
      catch { this.socket?.close(); }
    }
  }
  setUiValue<T>(key: string, fallback: T, action: T | ((previous: T) => T)) {
    const previous = Object.prototype.hasOwnProperty.call(this.state.uiValues, key) ? this.state.uiValues[key] as T : fallback;
    const value = typeof action === 'function' ? (action as (previous: T) => T)(previous) : action;
    if (JSON.stringify(value) !== JSON.stringify(previous)) this.patchUi({ [key]: value });
  }
  resetUi(prefix: string) { this.patchUi({}, [prefix]); }
  private receiveUi(ui: SharedUi) {
    if (ui.client_id === this.uiClientId) this.uiPending = this.uiPending.filter(value => value.id !== ui.mutation_id);
    const values = this.uiPending.reduce((result, patch) => this.applyUi(result, patch.changes, patch.prefixes), ui.values);
    this.update({ uiValues: values });
  }

  constructor() {
    try {
      const ids: unknown = JSON.parse(localStorage.getItem(STORAGE) || '[]');
      if (Array.isArray(ids)) this.remembered = new Set(ids.filter(v => typeof v === 'string').slice(-50));
    } catch { /* Browsers in private mode can disallow storage. */ }
  }
  getSnapshot = () => this.state;
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => this.listeners.delete(listener); };
  private update(patch: Partial<StoreState>) {
    if (this.stopped) return;
    this.state = { ...this.state, ...patch };
    this.listeners.forEach(listener => listener());
  }
  private persist() {
    try { localStorage.setItem(STORAGE, JSON.stringify(Array.from(this.remembered).slice(-50))); } catch { /* optional */ }
  }
  private result(result: CommandResult) {
    const previous = this.state.commands.find(v => v.request_id === result.request_id);
    // Locally restoring a delayed result must not regress a completed command to queued.
    if (previous && TERMINAL.has(previous.status) && !TERMINAL.has(result.status)) return;
    const merged = { ...previous, ...result };
    const commands = [merged, ...this.state.commands.filter(v => v.request_id !== result.request_id)].slice(0, 50);
    if (result.status === 'queued' || result.status === 'executing' || result.status === 'uncertain') this.remembered.add(result.request_id);
    else this.remembered.delete(result.request_id);
    this.persist();
    this.update({ commands });
  }
  async start() {
    this.stopped = false;
    this.controller = new AbortController();
    const refreshSession = () => fetch('/auth/session', { cache: 'no-store', signal: this.controller.signal })
      .then(response => { if (response.status === 401) location.replace('/auth/login'); })
      .catch(() => { /* Network recovery is handled by the existing reconnect flow. */ });
    refreshSession();
    this.sessionTimer = setInterval(refreshSession, 60 * 60 * 1000);
    api<Snapshot>('/state', this.controller.signal).then(snapshot => {
      if (!this.state.serverId) this.update({ devices: snapshot.devices, connection: snapshot.connection, resourceVersions: snapshot.resource_versions });
    }).catch(() => { if (!this.stopped) this.update({ error: '서버에 연결하는 중이에요.' }); });
    this.loadCapabilities();
    this.connect();
    this.freshnessTimer = setInterval(() => {
      if (this.state.link === 'connected' && Date.now() - this.lastMessage > 50000) this.socket?.close();
      // Refresh stale badges even when the network silently disappears.
      this.update({ devices: this.state.devices.map(d => ({ ...d,
        stale: d.stale || !d.observed_at || Date.now() - Date.parse(d.observed_at) > 30000,
      })) });
    }, 5000);
  }
  private async loadCapabilities() {
    try { this.update({ capabilities: await api<Capabilities[]>('/devices', this.controller.signal) }); } catch { /* retried on connection */ }
  }
  private connect() {
    if (this.stopped) return;
    const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(`${scheme}//${location.host}/api/v1/ws`);
    this.socket = socket;
    socket.onopen = () => { this.lastMessage = Date.now(); };
    socket.onmessage = event => {
      if (this.socket !== socket || this.stopped) return;
      this.lastMessage = Date.now();
      let message: { type: string; server_id: string; revision: number; request_id?: string; payload: unknown };
      try { message = JSON.parse(event.data); } catch { return; }
      if (message.type === 'heartbeat') {
        socket.send(JSON.stringify({ type: 'heartbeat.ack' }));
        return;
      }
      if (message.type === 'state.snapshot') {
        const snapshot = message.payload as Snapshot;
        this.uiPending = [];
        this.attempts = 0;
        this.update({ link: 'connected', serverId: message.server_id, revision: message.revision,
          devices: snapshot.devices, connection: snapshot.connection, resourceVersions: snapshot.resource_versions,
          generation: this.state.generation + 1, error: null, uiReady: true, uiEnabled: Boolean(snapshot.ui_state),
          ...(snapshot.ui_state ? { uiValues: snapshot.ui_state.values } : {}) });
        [...(snapshot.recent_commands || [])].reverse().forEach(result => this.result(result));
        snapshot.pending_commands.forEach(result => this.result(result));
        // Read persisted results; never automatically send a device command again.
        this.restoreResults();
        this.loadCapabilities();
        return;
      }
      if (message.server_id !== this.state.serverId || message.revision <= this.state.revision) return;
      this.update({ revision: message.revision });
      switch (message.type) {
        case 'ui.state': this.receiveUi(message.payload as SharedUi); break;
        case 'device.state': {
          const device = message.payload as Device;
          this.update({ devices: [...this.state.devices.filter(d => d.id !== device.id), device].sort((a, b) => a.id.localeCompare(b.id)) });
          break;
        }
        case 'connection.state': this.update({ connection: message.payload as Connection }); break;
        case 'command.result': this.result(message.payload as CommandResult); break;
        case 'resource.changed': {
          const p = message.payload as { device_id: string | null; resource: string; version: number };
          this.update({ resourceVersions: { ...this.state.resourceVersions, [`${p.device_id || 'shared'}:${p.resource}`]: p.version } });
          if (p.resource === 'model' || p.resource === 'devices') this.loadCapabilities();
          break;
        }
        case 'error': this.update({ error: (message.payload as { error: PublicError }).error?.message || '요청을 확인해 주세요.' }); break;
      }
    };
    socket.onerror = () => socket.close();
    socket.onclose = () => {
      if (this.socket !== socket || this.stopped) return;
      this.update({ link: 'reconnecting' });
      fetch('/auth/session', { cache: 'no-store', signal: this.controller.signal })
        .then(response => { if (response.status === 401) location.replace('/auth/login'); })
        .catch(() => { /* Retry the socket when the network returns. */ });
      const delay = Math.min(15000, 1000 * 2 ** Math.min(this.attempts++, 4)) + Math.random() * 250;
      this.reconnectTimer = setTimeout(() => this.connect(), delay);
    };
  }
  private async restoreResults() {
    await Promise.all(Array.from(this.remembered).map(async id => {
      try { this.result(await api<CommandResult>(`/commands/${encodeURIComponent(id)}`, this.controller.signal)); }
      catch (e) {
        if (this.stopped) return;
        // Preserve the unknown outcome without inventing a successful execution or retry.
        this.result({ request_id: id, device_id: null, status: 'uncertain', error: {
          code: 'COMMAND_UNCERTAIN', message: '이전 요청의 결과를 확인하지 못했어요. 현재 기기 상태를 확인해 주세요.',
        } });
      }
    }));
  }
  send(device: DeviceId | null, action: string, params: Record<string, unknown> = {}): string {
    if (this.state.link !== 'connected' || this.socket?.readyState !== WebSocket.OPEN) throw new Error('서버 연결을 확인한 뒤 다시 시도해 주세요.');
    const request_id = uuid();
    const result: CommandResult = { request_id, device_id: device, action, status: 'queued', created_at: new Date().toISOString() };
    this.result(result);
    try { this.socket.send(JSON.stringify({ type: 'command.execute', request_id, payload: { device_id: device, action, params } })); }
    catch {
      this.result({ ...result, status: 'uncertain', error: { code: 'COMMAND_UNCERTAIN', message: '전송 결과를 확인할 수 없어요. 기기 상태를 확인해 주세요.' } });
    }
    return request_id;
  }
  dismiss(id: string) {
    const result = this.state.commands.find(c => c.request_id === id);
    if (result && !TERMINAL.has(result.status)) return;
    this.remembered.delete(id); this.persist();
    this.update({ commands: this.state.commands.filter(c => c.request_id !== id) });
  }
  clearError() { this.update({ error: null }); }
  stop() {
    this.stopped = true;
    this.controller.abort();
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    if (this.freshnessTimer) clearInterval(this.freshnessTimer);
    if (this.sessionTimer) clearInterval(this.sessionTimer);
    this.socket?.close();
  }
}
