import { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, Check, ChevronRight, Footprints, Info, RefreshCw, Settings2, Volume2, Wifi } from 'lucide-react';
import { PageControls, usePage, usePageSize } from './pagination';
import { useSharedState } from './shared-ui';
import { useResource } from './context';
import { useControl } from './control-hooks';
import { COURSES, time } from './labels';
import { Button, InlineError, Select, Toggle } from './ui';
import type { DeviceId, Firmware } from './types';

type Value = string | number | boolean;
export function SettingsPanel({ id, view = 'all' }: { id: DeviceId; view?: string }) {
  const c = useControl(id);
  const settings = c.device?.settings || {};
  const [patch, setPatch] = useSharedState<Record<string, Value>>(`settings.${id}.patch`, {});
  const serialized = JSON.stringify(settings);
  useEffect(() => { setPatch(previous => Object.fromEntries(Object.entries(previous).filter(([k, v]) => (settings as Record<string, unknown>)[k] !== v))); }, [serialized]);

  function value(key: string, fallback: Value): Value { return patch[key] ?? (settings as Record<string, Value | null>)[key] ?? fallback; }
  function change(key: string, next: Value) { setPatch(old => { const result = { ...old }; if ((settings as Record<string, unknown>)[key] === next) delete result[key]; else result[key] = next; return result; }); }
  const firmware = useResource<Firmware>(`/devices/${id}/firmware`, `${id}:firmware`);
  const [error, setError] = useSharedState<string | null>(`settings.${id}.error`, null);
  function shared(action: string, device: DeviceId | null) { try { c.send(device, action, {}); setError(null); } catch (e) { setError((e as Error).message); } }
  const sharedBusy = c.commands.some(v => v.device_id === null && ['queued', 'executing'].includes(v.status));
  return <div className={`control-columns focused-control settings-panel-${view}`}><div className="control-primary"><section className="card settings-card"><div className="section-heading"><div><span className="overline">MAKE IT YOURS</span><h2>기기 설정</h2></div><Settings2 size={22} /></div>
    {id === 'shoecare' ? <>
      <Select label="소리 크기" value={String(value('sound_level', 'mid'))} disabled={c.locked} onChange={v => change('sound_level', v)}>{Object.entries({ off: '소리 끄기', low: '작게', mid: '보통', high: '크게', very_high: '아주 크게' }).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
      <div className="form-grid"><Select label="종료 멜로디" value={Number(value('end_melody', 0))} disabled={c.locked} onChange={v => change('end_melody', Number(v))}><option value={0}>멜로디 1</option><option value={1}>멜로디 2</option></Select><Select label="기기 초기 화면" value={Number(value('initial_screen', 0))} disabled={c.locked} onChange={v => change('initial_screen', Number(v))}>{[0, 1, 2, 3].map(n => <option key={n} value={n}>화면 {n + 1}</option>)}</Select></div>
      <Toggle label="코스 자동 정렬" description="기기의 코스 자동 정렬을 사용해요" checked={settings.auto_order_courses == null ? null : Boolean(value('auto_order_courses', false))} disabled={c.locked} onChange={v => change('auto_order_courses', v)} />
    </> : <>
      <Toggle label="터치음" description="기기 패널을 조작할 때 소리를 내요" checked={settings.touch_sound_enabled == null ? null : Boolean(value('touch_sound_enabled', false))} disabled={c.locked} onChange={v => change('touch_sound_enabled', v)} />
      <Toggle label="앱 알림" description="LG 앱의 기기 상태 알림을 받아요" checked={settings.notifications_enabled == null ? null : Boolean(value('notifications_enabled', false))} disabled={c.locked} onChange={v => change('notifications_enabled', v)} />
      <div className="form-grid"><Select label="문 열림 알림음" value={String(value('door_alarm_sound', 'default'))} disabled={c.locked} onChange={v => change('door_alarm_sound', v)}><option value="default">기본 알림음</option>{[1, 2, 3, 4].map(n => <option key={n} value={`melody_${n}`}>멜로디 {n}</option>)}</Select><Select label="문 열림 알림 시간" value={Number(value('door_alarm_delay_seconds', 120))} disabled={c.locked} onChange={v => change('door_alarm_delay_seconds', Number(v))}>{[60, 90, 120, 150, 180, 210, 240, 270, 300, 360, 420, 480, 540, 600].map(n => <option value={n} key={n}>{n / 60}분 후</option>)}</Select></div>
    </>}
    <div className="settings-save"><p className="field-hint">{Object.keys(patch).length ? `${Object.keys(patch).length}개 항목을 변경했어요.` : '변경할 설정을 선택해 주세요.'}</p><Button variant="primary" disabled={c.locked || !Object.keys(patch).length} onClick={() => c.request('settings.update', { patch })}><Check size={18} />설정 저장</Button></div><InlineError message={c.error} />
  </section>{id === 'shoecare' && <PanelCourses />}</div>
  <aside className="control-aside"><section className="card device-info-card"><div className="section-heading"><div><span className="overline">CONNECTED WITH CARE</span><h2>기기 정보</h2></div><Info size={20} /></div><dl className="info-list"><div><dt>기기</dt><dd>{c.device?.name || '확인 중'}</dd></div><div><dt>모델</dt><dd>{c.device?.model || '확인 중'}</dd></div><div><dt>최근 확인</dt><dd>{time(c.device?.observed_at)}</dd></div><div><dt>연결 모듈 버전</dt><dd>{firmware.data?.modem.version || (firmware.error ? '확인할 수 없음' : '확인 중')}</dd></div></dl><p className="fine-print">모델과 연결 모듈 정보를 확인할 수 있어요.</p><Button className="full-width" disabled={c.busy || c.link !== 'connected'} onClick={() => shared('model.refresh', id)}><RefreshCw size={16} />기기 정보 확인</Button></section>
    <section className="card connection-card"><span className="round-icon"><Wifi size={22} /></span><h3>연결 상태</h3><p>{c.connection.state === 'READY' ? '기기와 정상적으로 연결되어 있어요.' : '기기 연결 상태를 확인해 주세요.'}</p><Button className="full-width" disabled={c.link !== 'connected' || sharedBusy || c.busy} onClick={() => shared('connection.reconnect', null)}>연결 다시 확인<RefreshCw size={16} /></Button><InlineError message={error} /></section>
  </aside></div>;
}
function PanelCourses() {
  const c = useControl('shoecare');
  const actual = c.device?.settings.panel_courses;
  const [items, setItems] = useSharedState<string[]>('settings.shoe.panel.items', actual || []);
  const [dirty, setDirty] = useSharedState('settings.shoe.panel.dirty', false);
  const [adding, setAdding] = useSharedState('settings.shoe.panel.adding', '');
  useEffect(() => { if (!dirty && actual) setItems(actual); else if (JSON.stringify(items) === JSON.stringify(actual)) setDirty(false); }, [JSON.stringify(actual), dirty]);
  const pageSize = usePageSize(3, 2, '(max-width:720px), (max-height:700px)');
  const pagination = usePage(items, pageSize, 'pages.shoe.panel');
  const missing = Object.keys(COURSES).filter(key => key !== 'none' && !items.includes(key));
  const nextCourse = missing.includes(adding) ? adding : missing[0] || '';
  const locked = c.locked || c.device?.state.power !== 'on' || c.device.state.operation !== 'idle';
  function move(index: number, direction: number) { setItems(old => { const next = [...old]; [next[index], next[index + direction]] = [next[index + direction], next[index]]; return next; }); setDirty(true); pagination.setPage(Math.floor((index + direction) / pageSize)); }
  function toggle(key: string) { setItems(old => old.includes(key) ? old.filter(v => v !== key) : [...old, key]); setDirty(true); }
  return <section className="card panel-courses-card"><div className="section-heading"><div><span className="overline">YOUR FAVORITES, FIRST</span><h2>기기 패널의 코스 순서</h2><p>기기 패널에 표시할 코스를 정렬합니다.</p></div><Footprints size={22} /></div>
    <div className="panel-course-list">{pagination.items.map((key, row) => { const index = pagination.offset + row; return <div className="panel-course" key={key}><span className="order-number">{String(index + 1).padStart(2, '0')}</span><strong>{COURSES[key]?.name || key}</strong><button className="icon-button" aria-label={`${COURSES[key]?.name} 위로`} disabled={locked || index === 0} onClick={() => move(index, -1)}><ArrowUp size={18} /></button><button className="icon-button" aria-label={`${COURSES[key]?.name} 아래로`} disabled={locked || index === items.length - 1} onClick={() => move(index, 1)}><ArrowDown size={18} /></button><button className="icon-button course-remove" aria-label={`${COURSES[key]?.name} 패널에서 제외`} disabled={locked} onClick={() => toggle(key)}>−</button></div>; })}</div><PageControls {...pagination} label="패널 코스" />
    {missing.length > 0 && <div className="add-panel-course"><Select label="추가할 코스" value={nextCourse} disabled={locked} onChange={setAdding}>{missing.map(key => <option key={key} value={key}>{COURSES[key].name}</option>)}</Select><Button disabled={locked || !nextCourse} onClick={() => { toggle(nextCourse); setAdding(''); }}>추가</Button></div>}

    <div className="settings-save"><p className="field-hint">대기 상태에서 변경합니다.<br />저장 시 코스 자동 정렬이 해제됩니다.</p><Button variant="primary" disabled={locked || !dirty || JSON.stringify(items) === JSON.stringify(actual) || !items.length} onClick={() => c.request('panel_courses.set', { courses: items })}>코스 순서 저장</Button></div><InlineError message={c.error} />
  </section>;
}
