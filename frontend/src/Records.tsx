import { useSharedState } from './shared-ui';
import { CalendarDays, Clock3, Footprints, History as HistoryIcon, RefreshCw, Zap } from 'lucide-react';
import { PageControls, usePage, usePageSize } from './pagination';
import { useResource } from './context';
import { COURSES, numeric } from './labels';
import { Button, InlineError, ResourceMessage } from './ui';
import type { DeviceId, Energy, History } from './types';

interface DoorHistory { items: { date: string; open_count: number; open_seconds: number }[] }
export function Records({ id, view = 'all' }: { id: DeviceId; view?: string }) {
  const today = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
  const [month, setMonth] = useSharedState(`records.${id}.month`, today.slice(0, 7));
  const date = /^\d{4}-\d{2}$/.test(month) ? month : new Date().toISOString().slice(0, 7);
  const [year, m] = date.split('-').map(Number);
  const end = date === today.slice(0, 7) ? today : `${date}-${String(new Date(year, m, 0).getDate()).padStart(2, '0')}`;
  const query = `?start_date=${date}-01&end_date=${end}&period=day`;
  const energy = useResource<Energy>(`/devices/${id}/energy${query}`, `${id}:energy`, 60000);
  const history = useResource<History>(id === 'shoecare' ? '/devices/shoecare/history?count=10' : null, 'shoecare:history');
  const doors = useResource<DoorHistory>(id === 'winecellar' ? `/devices/winecellar/door-history${query}` : null, 'winecellar:door_history');
  const pageSize = usePageSize(3, 2);
  const historyPage = usePage(history.data?.items || [], pageSize, `pages.${id}.history`);
  const doorPage = usePage(doors.data?.items || [], pageSize, `pages.${id}.doors`);
  const energyPage = usePage(energy.data?.items || [], 7, `pages.${id}.energy`);
  const known = energy.data?.items.filter(v => v.consumption != null) || [];
  const total = known.length ? known.reduce((s, v) => s + (v.consumption || 0), 0) : null;
  const max = Math.max(1, ...known.map(v => v.consumption || 0));
  return <div className={`records-layout records-panel-${view}`}><section className="card records-energy"><div className="section-heading"><div><span className="overline">SMALL CHANGES, BETTER DAYS</span><h2>전력 사용량</h2></div><label className="month-picker"><CalendarDays size={18} /><input type="month" aria-label="조회 월" max={today.slice(0, 7)} value={month} onChange={e => setMonth(e.target.value)} /></label></div><div className="energy-total"><span>선택한 달 전력 사용량</span><strong>{total == null ? '—' : (total / 1000).toFixed(2)}<small>kWh</small></strong></div>
    {known.length ? <div className="bar-chart" role="img" aria-label={`${date} 일별 전력 사용량`}><div className="chart-bars">{energyPage.items.map((item, index) => <div className="chart-column" key={item.date + index}><div className="chart-value">{item.consumption == null ? '—' : `${item.consumption} Wh`}</div><div className="chart-bar-track"><div style={{ height: `${Math.max(item.consumption ? 3 : 0, (item.consumption || 0) / max * 100)}%` }} /></div><span>{item.date.slice(-2)}</span></div>)}</div></div> : <ResourceMessage loading={energy.loading} error={energy.error} empty="이 기간에는 에너지 기록이 없어요" retry={energy.refresh} />}
    <PageControls {...energyPage} label="일별 전력" />
    <InlineError message={energy.error && energy.data ? '기록을 갱신하지 못해 마지막으로 확인한 값을 표시합니다.' : null} /><div className="list-footer"><span>기기가 제공한 사용 기록을 표시합니다.</span><button className="text-button" onClick={energy.refresh}><RefreshCw size={14} />새로고침</button></div></section>
    {id === 'shoecare' ? <section className="card records-history"><div className="section-heading"><div><span className="overline">A HISTORY OF CARE</span><h2>최근 케어 기록</h2></div><HistoryIcon size={21} /></div>{history.data?.items.length ? <div className="history-list">{historyPage.items.map((item, i) => <div className="history-item" key={`${item.timestamp}-${i}`}><span className="round-icon"><Footprints size={20} /></span><div><strong>{COURSES[item.upper?.course || '']?.name || '케어 기록'}</strong><p>{item.timestamp ? new Date(item.timestamp).toLocaleString('ko-KR', { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '기록 시각 확인 중'}</p></div><span>{item.upper?.initial_minutes == null ? '—' : `${item.upper.initial_minutes}분 설정`}</span></div>)}</div> : <ResourceMessage loading={history.loading} error={history.error} empty="아직 케어 기록이 없어요" retry={history.refresh} />}<PageControls {...historyPage} label="케어 기록" /></section>
    : <section className="card door-history-card"><div className="section-heading"><div><span className="overline">A LITTLE DAILY RHYTHM</span><h2>문 열림 기록</h2></div><Clock3 size={21} /></div>{doors.data?.items.length ? <><div className="door-history-summary"><div><span>열린 횟수</span><strong>{doors.data.items.reduce((s, v) => s + (v.open_count || 0), 0)}<small>회</small></strong></div><div><span>열린 시간</span><strong>{doors.data.items.reduce((s, v) => s + (v.open_seconds || 0), 0)}<small>초</small></strong></div></div><div className="history-list">{doorPage.items.map((item, i) => <div className="history-item" key={`${item.date}-${i}`}><span>{item.date}</span><strong>{item.open_count}회</strong><small>{item.open_seconds}초</small></div>)}</div></> : <ResourceMessage loading={doors.loading} error={doors.error} empty="이 기간에는 문 열림 기록이 없어요" retry={doors.refresh} />}<PageControls {...doorPage} label="문 열림 기록" /></section>}
  </div>;
}
