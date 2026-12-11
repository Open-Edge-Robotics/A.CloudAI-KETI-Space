import { createContext, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { api, SpaceClient } from './client';
import type { DeviceId } from './types';

const Context = createContext<SpaceClient | null>(null);
export function SpaceProvider({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new SpaceClient());
  useEffect(() => { client.start(); return () => client.stop(); }, [client]);
  return <Context.Provider value={client}>{children}</Context.Provider>;
}
export function useSpaceClient() {
  const client = useContext(Context);
  if (!client) throw new Error('SpaceProvider missing');
  return client;
}
export function useSpace() {
  const client = useSpaceClient();
  const state = useSyncExternalStore(client.subscribe, client.getSnapshot);
  const send = useMemo(() => client.send.bind(client), [client]);
  const patchUi = useMemo(() => client.patchUi.bind(client), [client]);
  const resetUi = useMemo(() => client.resetUi.bind(client), [client]);
  return { ...state, send, patchUi, resetUi, dismiss: client.dismiss.bind(client), clearError: client.clearError.bind(client) };
}
export function useResource<T>(path: string | null, resourceKey: string, interval = 0) {
  const { resourceVersions, generation } = useSpace();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);
  const version = resourceVersions[resourceKey] || 0;
  const lastPath = useRef(path);
  useEffect(() => {
    if (lastPath.current !== path) { setData(null); setError(null); lastPath.current = path; }
    if (!path) { setLoading(false); return; }
    const controller = new AbortController();
    setLoading(true);
    api<T>(path, controller.signal).then(value => { if (!controller.signal.aborted) { setData(value); setError(null); } })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [path, version, generation, reload]);
  useEffect(() => {
    if (!interval || !path) return;
    const timer = setInterval(() => setReload(n => n + 1), interval);
    return () => clearInterval(timer);
  }, [interval, path]);
  return { data, error, loading, refresh: () => setReload(n => n + 1) };
}
export function useDevice(id: DeviceId) {
  const space = useSpace();
  const device = space.devices.find(d => d.id === id);
  const busy = space.commands.some(c => c.device_id === id && (c.status === 'queued' || c.status === 'executing'));
  const unavailable = space.link !== 'connected' || !device || device.stale || device.online !== true;
  const supports = (action: string) => Boolean(space.capabilities.find(d => d.id === id)?.capabilities.actions[action]);
  return { ...space, device, busy, unavailable, supports };
}
