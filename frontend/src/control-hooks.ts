import { useEffect, useRef, useState } from 'react';
import { useSharedState } from './shared-ui';
import { useDevice, useSpace } from './context';
import type { DeviceId } from './types';

export function useControl(id: DeviceId) {
  const control = useDevice(id);
  const [error, setError] = useSharedState<string | null>(`control.${id}.error`, null);
  function request(action: string, params: Record<string, unknown> = {}) {
    try { const requestId = control.send(id, action, params); setError(null); return requestId; }
    catch (e) { setError((e as Error).message); return null; }
  }
  return { ...control, request, error, locked: control.unavailable || control.busy };
}
export function useDraft<T>(actual: T, key: string) {
  const { patchUi } = useSpace();
  const [value, setValue] = useSharedState(`${key}.value`, actual);
  const [dirty, setDirty] = useSharedState(`${key}.dirty`, false);
  const last = useRef(actual);
  useEffect(() => {
    if (JSON.stringify(actual) !== JSON.stringify(last.current)) {
      last.current = actual;
      if (!dirty || JSON.stringify(actual) === JSON.stringify(value)) { setValue(actual); setDirty(false); }
    }
  }, [actual, dirty, value]);
  return { value, dirty, set: (next: T) => patchUi({ [`${key}.value`]: next, [`${key}.dirty`]: JSON.stringify(next) !== JSON.stringify(last.current) }),
    reset: () => patchUi({ [`${key}.value`]: last.current, [`${key}.dirty`]: false }) };
}
