import { useEffect, useRef } from 'react';
import { Activity, ArrowLeft, CalendarClock, Footprints, History, Lightbulb, ListOrdered, Play, Settings2, SlidersHorizontal, Thermometer, Wine, X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { useSharedState } from './shared-ui';
import { useDevice, useSpace } from './context';
import { DeviceBadge } from './Dashboard';
import { ShoeArt, WineArt } from './DeviceArt';
import { ShoeControl } from './ShoeControl';
import { SchedulePanel, WineControl } from './WineControl';
import { SettingsPanel } from './Settings';
import { Records } from './Records';
import { Collection } from './Collection';
import type { DeviceId } from './types';

type Item = { key: string; label: string; icon: LucideIcon };
const SHOE_MENU: Item[] = [
  { key: 'operation', label: '운전', icon: Play },
  { key: 'course', label: '코스', icon: Footprints },
  { key: 'options', label: '듀얼·보관', icon: SlidersHorizontal },
  { key: 'reservation', label: '예약', icon: CalendarClock },
  { key: 'settings', label: '설정', icon: Settings2 },
  { key: 'records', label: '기록', icon: History },
];
const WINE_MENU: Item[] = [
  { key: 'temperature', label: '온도', icon: Thermometer },
  { key: 'light', label: '조명', icon: Lightbulb },
  { key: 'schedule', label: '조명 예약', icon: CalendarClock },
  { key: 'collection', label: '와인 목록', icon: Wine },
  { key: 'settings', label: '설정', icon: Settings2 },
  { key: 'records', label: '기록', icon: History },
];

export function ControlWorkspace() {
  const { patchUi } = useSpace();
  const [id] = useSharedState<DeviceId>('control.device', () => new URLSearchParams(location.search).get('device') === 'winecellar' ? 'winecellar' : 'shoecare');
  const [active] = useSharedState<DeviceId | null>('control.bubbles.active', null);
  const [panelOpen] = useSharedState('control.bubbles.panelOpen', false);
  return <div className={`control-workspace bubble-workspace ${panelOpen && active ? 'branches-open' : ''}`} onClick={event => {
    if (!active || (event.target as Element).closest('button, a, input, select, textarea, label, [role="switch"], [role="dialog"]')) return;
    patchUi({ 'control.bubbles.active': null, 'control.bubbles.panelOpen': false });
  }}>
    <div className={`bubble-layout ${active ? 'has-expanded' : ''} ${panelOpen && active ? 'has-branches' : ''}`} data-device={id}>
      {(['shoecare', 'winecellar'] as const).map(device => <DeviceBubble key={device} id={device} expanded={active === device} dimmed={active != null && active !== device} />)}
    </div>
    {panelOpen && active && <FunctionPanel key={id} id={id} />}
  </div>;
}

function DeviceBubble({ id, expanded, dimmed }: { id: DeviceId; expanded: boolean; dimmed: boolean }) {
  const c = useDevice(id);
  const { patchUi } = useSpace();
  const name = id === 'shoecare' ? '슈케어' : '와인셀러';
  const menu = id === 'shoecare' ? SHOE_MENU : WINE_MENU;
  const [selected] = useSharedState(`control.${id}.selected`, menu[0].key);
  const [branchOpen] = useSharedState('control.bubbles.panelOpen', false);
  const hubRef = useRef<HTMLButtonElement>(null);
  function close() { patchUi({ 'control.bubbles.active': null, 'control.bubbles.panelOpen': false }); hubRef.current?.focus(); }
  useEffect(() => {
    if (!expanded) return;
    const listener = (event: KeyboardEvent) => { if (event.key === 'Escape') close(); };
    document.addEventListener('keydown', listener);
    return () => document.removeEventListener('keydown', listener);
  }, [expanded]);
  return <section className={`bubble-group ${expanded ? 'expanded menu-expanded' : ''} ${dimmed ? 'dimmed' : ''}`} aria-label={`${name} 기능 선택`}>
    <div className="radial-stage">
      <div className="radial-orbit" aria-hidden="true" />
      <button id={`bubble-${id}`} ref={hubRef} type="button" className="hub-device bubble-device" aria-label={`${name} 메뉴 ${expanded ? '접기' : '펼치기'}`} aria-expanded={expanded} aria-controls={`radial-${id}`} onClick={() => patchUi({ 'control.device': id, 'shell.path': `/control?device=${id}`, 'control.bubbles.active': expanded ? null : id, 'control.bubbles.panelOpen': false })}>
        {id === 'shoecare' ? <ShoeArt active={c.device?.state.operation === 'running'} /> : <WineArt lit={(c.device?.state.light?.brightness_percent || 0) > 0} />}
        <span className="hub-menu-indicator">{expanded ? <X size={20} /> : <SlidersHorizontal size={20} />}</span>
      </button>
      <div className="radial-menu" id={`radial-${id}`} role="tablist" aria-label="기기 기능" hidden={!expanded} onKeyDown={event => {
        const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
        const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
        const delta = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 0;
        if (delta || event.key === 'Home' || event.key === 'End') { event.preventDefault(); buttons[event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 : (index + delta + buttons.length) % buttons.length]?.focus(); }
      }}>
        {menu.map((entry, index) => {
          const angle = (-90 + index * 60) * Math.PI / 180;
          const Icon = entry.icon;
          return <button type="button" role="tab" key={entry.key} aria-selected={selected === entry.key} className={`radial-item ${selected === entry.key ? 'selected' : ''}`} style={{ left: `${50 + Math.cos(angle) * 39}%`, top: `${50 + Math.sin(angle) * 39}%` }} onClick={() => {
            patchUi({ [`control.${id}.selected`]: entry.key, 'control.device': id, 'control.bubbles.active': id, 'control.bubbles.panelOpen': !(branchOpen && selected === entry.key) });
            requestAnimationFrame(() => document.getElementById('device-function-panel')?.focus());
          }}><Icon size={24} /><span>{entry.label}</span></button>;
        })}
      </div>
    </div>
    <div className="bubble-caption"><h1>{name}</h1><DeviceBadge device={c.device} /></div>
    {c.unavailable && <p className="bubble-offline" role="status">{c.link !== 'connected' ? '서버 연결 확인 중' : c.device?.online === false ? '기기 오프라인' : '최신 상태 확인 중'}</p>}
  </section>;
}

function FunctionPanel({ id }: { id: DeviceId }) {
  const { patchUi } = useSpace();
  const menu = id === 'shoecare' ? SHOE_MENU : WINE_MENU;
  const [selected] = useSharedState(`control.${id}.selected`, menu[0].key);
  const [section, setSection] = useSharedState(`control.${id}.settings`, 'general');
  const [recordSection, setRecordSection] = useSharedState(`control.${id}.records`, 'energy');
  const item = menu.find(v => v.key === selected) || menu[0];
  const shoePanel = ['operation', 'course', 'options', 'reservation'].includes(selected);
  return <section tabIndex={-1} className="bubble-branches" id="device-function-panel" aria-label={`${item.label} 조작`}>
      <header className="branch-heading"><div><button className="icon-button" aria-label="기기 기능 메뉴 열기" onClick={() => patchUi({ 'control.bubbles.panelOpen': false, 'control.bubbles.active': id })}><ArrowLeft size={22} /></button><item.icon size={23} /><span className="function-device-label">{id === 'shoecare' ? '슈케어' : '와인셀러'}</span><h2>{item.label}</h2></div>
        {selected === 'settings' && <div className="function-subtabs" role="tablist" aria-label="설정 항목">{[
          ['general', '기기 설정', Settings2], ...(id === 'shoecare' ? [['panel', '패널 순서', ListOrdered]] : []), ['info', '기기 정보', Activity], ['connection', '연결', Activity],
        ].map(([key, label]) => <button key={String(key)} role="tab" aria-selected={section === key} onClick={() => setSection(String(key))}>{String(label)}</button>)}</div>}
        {selected === 'records' && <div className="function-subtabs" role="tablist" aria-label="기록 종류">{[['energy', '전력'], ['history', id === 'shoecare' ? '케어 기록' : '문 열림 기록']].map(([key, label]) => <button key={key} role="tab" aria-selected={recordSection === key} onClick={() => setRecordSection(key)}>{label}</button>)}</div>}
        <button className="icon-button" aria-label="하위 버블 접기" onClick={() => patchUi({ 'control.bubbles.panelOpen': false, 'control.bubbles.active': id })}><X size={23} /></button>
      </header>
      <div className="function-body bubble-leaves">
        {id === 'shoecare' && shoePanel && <ShoeControl view={selected} />}
        {id === 'winecellar' && ['temperature', 'light'].includes(selected) && <WineControl view={selected} />}
        {selected === 'schedule' && <SchedulePanel compact />}
        {selected === 'collection' && <Collection compact />}
        {selected === 'settings' && <SettingsPanel id={id} view={section} />}
        {selected === 'records' && <Records id={id} view={recordSection} />}
      </div>
        </section>;
}
