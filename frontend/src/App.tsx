import { RobotRequests } from './RobotRequests';
import { useEffect, useState, type MouseEvent } from 'react';
import { Bot, BellRing, Check, CircleAlert, LayoutDashboard, LoaderCircle, PanelLeftClose, PanelLeftOpen, RefreshCw, SlidersHorizontal, Wifi, WifiOff, X } from 'lucide-react';
import { useSpace } from './context';
import { useSharedState } from './shared-ui';
import { Concierge } from './Concierge';
import { Dashboard } from './Dashboard';
import { KetiLogo } from './KetiLogo';
import { ControlWorkspace } from './ControlWorkspace';
import { COMMANDS, STATUS } from './labels';
import type { CommandResult } from './types';

function Clock() {
  const [date, setDate] = useState(new Date());
  useEffect(() => { const id = setInterval(() => setDate(new Date()), 1000); return () => clearInterval(id); }, []);
  return <div className="clock"><strong>{date.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', hour12: false })}</strong><span>{date.toLocaleDateString('ko-KR', { month: 'long', day: 'numeric', weekday: 'long' })}</span></div>;
}
function Rail({ control, concierge, robot, hidden }: { control: boolean; concierge: boolean; robot: boolean; hidden: boolean }) {
  return <aside id="space-navigation" className="rail" hidden={hidden}><a className="brand-mark" href="/dashboard" aria-label="KETI Space 대시보드"><KetiLogo /></a><nav aria-label="주 메뉴"><a href="/dashboard" className={!control && !concierge && !robot ? 'selected' : ''} aria-current={!control && !concierge && !robot ? 'page' : undefined}><LayoutDashboard size={23} strokeWidth={1.7} /><span>대시보드</span></a><a href="/control" className={control ? 'selected' : ''} aria-current={control ? 'page' : undefined}><SlidersHorizontal size={23} strokeWidth={1.7} /><span>기기 제어</span></a><a href="/concierge" className={concierge ? 'selected' : ''} aria-current={concierge ? 'page' : undefined}><BellRing size={23} strokeWidth={1.7} /><span>컨시어지</span></a><a href="/robot" className={robot ? 'selected' : ''} aria-current={robot ? 'page' : undefined}><Bot size={23} strokeWidth={1.7} /><span>로봇 요청</span></a></nav><div className="rail-bottom"><form action="/auth/logout" method="post"><button className="text-button" type="submit">로그아웃</button></form><span className="institute-name">한국전자<br />기술연구원</span></div></aside>;
}
export function App() {
  const s = useSpace();
  const [screenPath] = useSharedState('shell.path', location.pathname + location.search);
  const robot = screenPath.split('?')[0] === '/robot';
  const concierge = screenPath.split('?')[0] === '/concierge';
  const control = screenPath.split('?')[0].startsWith('/control');
  const [menuHidden, setMenuHidden] = useSharedState('shell.menuHidden', false);
  const [error, setError] = useSharedState<string | null>('shell.error', null);
  function toggleMenu() { setMenuHidden(value => !value); }
  useEffect(() => {
    if (location.pathname + location.search !== screenPath) history.replaceState(null, '', screenPath);
  }, [screenPath]);
  useEffect(() => {
    const back = () => {
      const path = location.pathname + location.search;
      if (['/dashboard', '/control', '/concierge', '/robot'].includes(location.pathname)) {
        const device = new URLSearchParams(location.search).get('device');
        s.patchUi({ 'shell.path': path, ...(device === 'shoecare' || device === 'winecellar' ? { 'control.device': device } : {}) });
      }
    };
    addEventListener('popstate', back);
    return () => removeEventListener('popstate', back);
  }, [s.patchUi]);
  function navigate(event: MouseEvent<HTMLDivElement>) {
    const anchor = (event.target as Element).closest('a[href]');
    if (!anchor || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
    const url = new URL(anchor.getAttribute('href')!, location.href);
    if (url.origin !== location.origin || !['/dashboard', '/control', '/concierge', '/robot'].includes(url.pathname)) return;
    event.preventDefault();
    history.pushState(null, '', url.pathname + url.search);
    const device = url.searchParams.get('device');
    s.patchUi({ 'shell.path': url.pathname + url.search, ...(device === 'shoecare' || device === 'winecellar' ? { 'control.device': device } : {}) });
  }
  function refresh() { try { s.send(null, 'state.refresh'); setError(null); } catch (e) { setError((e as Error).message); } }
  const sharedBusy = s.commands.some(c => c.device_id === null && ['queued', 'executing'].includes(c.status));
  const healthy = s.link === 'connected' && s.connection.state === 'READY';
  useEffect(() => { document.title = `${robot ? '로봇 요청' : concierge ? '컨시어지' : control ? '기기 제어' : '대시보드'} · KETI Space`; }, [control, concierge, robot]);
  return <div onClickCapture={navigate} className={`app-shell ${robot ? 'robot-view' : concierge ? 'concierge-view' : control ? 'control-view' : 'dashboard-view'} ${menuHidden ? 'menu-hidden' : ''}`}><Rail control={control} concierge={concierge} robot={robot} hidden={menuHidden} /><div className="workspace"><header className="topbar"><div className="topbar-brand"><button className="icon-button menu-toggle" aria-label={menuHidden ? '메뉴 펼치기' : '메뉴 숨기기'} aria-expanded={!menuHidden} aria-controls="space-navigation" onClick={toggleMenu}>{menuHidden ? <PanelLeftOpen size={23} /> : <PanelLeftClose size={23} />}</button><a href="/dashboard" className="wordmark keti-wordmark" aria-label="KETI Space"><KetiLogo /><span>Space</span></a></div><div className="topbar-right"><div className={`connection-label ${healthy ? 'healthy' : ''}`}>{s.link === 'connected' ? <Wifi size={16} /> : <WifiOff size={16} />}<span>{healthy ? '실시간 연결' : s.link === 'connected' ? '기기 연결 확인 중' : s.link === 'connecting' ? '공간 연결 중' : '다시 연결 중'}</span></div><button className="icon-button header-refresh" aria-label="기기 상태 새로고침" disabled={s.link !== 'connected' || sharedBusy} onClick={refresh}><RefreshCw size={18} className={sharedBusy ? 'spin' : ''} /></button><span className="topbar-divider" /><Clock /></div></header>
    <main className="main-content">{(error || s.error) && <div className="app-notice" role="alert"><CircleAlert size={18} /><span>{error || s.error}</span><button className="icon-button" aria-label="안내 닫기" onClick={() => { setError(null); s.clearError(); }}><X size={17} /></button></div>}
      {s.uiReady ? robot ? <RobotRequests /> : concierge ? <Concierge /> : control ? <ControlWorkspace /> : <Dashboard /> : <div className="loading-line"><LoaderCircle className="spin" size={20} />화면 연결 중</div>}
    </main>
  </div>{control && <CommandFeedback />}</div>;
}
function CommandFeedback() {
  const { commands, dismiss } = useSpace();
  const [hidden, setHidden] = useSharedState<string[]>('toast.hidden', []);
  const visible = commands.filter(c => !hidden.includes(c.request_id)).slice(0, 2);
  return <div className="command-feedback" aria-live="polite" aria-relevant="additions text">{visible.map(command => <CommandToast key={command.request_id} command={command} onHide={() => { if (['queued', 'executing'].includes(command.status)) return; setHidden(old => Array.from(new Set([...old, command.request_id])).slice(-50)); if (command.status === 'uncertain') dismiss(command.request_id); }} />)}</div>;
}
function CommandToast({ command, onHide }: { command: CommandResult; onHide: () => void }) {
  const { send, link } = useSpace();
  const pending = ['queued', 'executing'].includes(command.status);
  useEffect(() => { if (command.status !== 'confirmed') return; const timer = setTimeout(onHide, 6000); return () => clearTimeout(timer); }, [command.status, command.request_id]);
  return <div className={`command-toast ${command.status}`}><span className="toast-icon">{pending ? <LoaderCircle size={20} className="spin" /> : command.status === 'confirmed' ? <Check size={20} /> : <CircleAlert size={20} />}</span><div><strong>{COMMANDS[command.action || ''] || '기기 요청'}<span>{STATUS[command.status]}</span></strong>{command.error && <p>{command.error.message}</p>}{command.status === 'uncertain' && <button className="text-button" disabled={link !== 'connected'} onClick={() => { try { send(null, 'state.refresh', command.device_id ? { device_ids: [command.device_id] } : {}); } catch { /* link status is shown globally */ } }}>현재 상태 확인<RefreshCw size={13} /></button>}</div>{!pending && <button className="icon-button" onClick={onHide} aria-label="요청 알림 닫기"><X size={17} /></button>}</div>;
}
