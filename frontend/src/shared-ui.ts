import { useCallback, useMemo, useSyncExternalStore, type Dispatch, type SetStateAction } from 'react';
import { useSpaceClient } from './context';

// Only state changes cross the wire. Remote updates never invoke click handlers.
export function useSharedState<T>(key: string, initial: T | (() => T)): [T, Dispatch<SetStateAction<T>>] {
  const client = useSpaceClient();
  const snapshot = useSyncExternalStore(client.subscribe, client.getSnapshot);
  const fallback = useMemo(() => typeof initial === 'function' ? (initial as () => T)() : initial, [key]);
  const value = Object.prototype.hasOwnProperty.call(snapshot.uiValues, key) ? snapshot.uiValues[key] as T : fallback;
  const set = useCallback<Dispatch<SetStateAction<T>>>(action => client.setUiValue(key, fallback, action), [client, key, fallback]);
  return [value, set];
}
