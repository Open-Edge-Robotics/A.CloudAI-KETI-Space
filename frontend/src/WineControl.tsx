import { useEffect, useState } from 'react';
import { CalendarClock, Clock3, Lightbulb, Minus, MoreHorizontal, Pencil, Plus, Sun, Thermometer, Trash2, Wine as WineIcon } from 'lucide-react';
import { PageControls, usePage, usePageSize } from './pagination';
import { useSharedState } from './shared-ui';
import { useResource, useSpace } from './context';
import { useControl, useDraft } from './control-hooks';
import { WineArt } from './DeviceArt';
import { MODES, numeric } from './labels';
import { Button, Empty, InlineError, Modal, ResourceMessage } from './ui';
import type { LightSchedule, Schedules } from './types';

export function WineControl({ view = 'all' }: { view?: string }) {
  const c = useControl('winecellar');
  const temp = useDraft(c.device?.state.target_temperature_c ?? 18, 'wine.temperature');
  const light = useDraft(c.device?.state.light?.brightness_percent ?? 0, 'wine.light');
  const mode = c.device?.state.light?.mode;
  return <div className={`control-columns focused-control wine-panel-${view}`}><div className="control-primary">
    <section className="card temperature-card"><div className="section-heading"><div><span className="overline">JUST THE RIGHT TEMPERATURE</span><h2>온도 설정</h2></div><span className="round-icon"><Thermometer size={21} /></span></div>
      <div className="temperature-control-body"><div><span className="muted">원하는 설정 온도</span><div className="temperature-stepper"><button className="step-button" aria-label="온도 낮추기" disabled={c.locked || temp.value <= 5} onClick={() => temp.set(temp.value - 1)}><Minus size={23} /></button><strong>{c.device?.state.target_temperature_c == null ? '—' : temp.value}<span>°C</span></strong><button className="step-button" aria-label="온도 높이기" disabled={c.locked || temp.value >= 18} onClick={() => temp.set(temp.value + 1)}><Plus size={23} /></button></div>
        <input className="range" type="range" min="5" max="18" step="1" value={temp.value} aria-label="설정 온도" disabled={c.locked} onChange={e => temp.set(Number(e.target.value))} /><div className="range-labels"><span>5°C</span><span>18°C</span></div><div className="temperature-actions"><p className="field-hint">현재 설정 {numeric(c.device?.state.target_temperature_c)}°C<span>실측 온도가 아닌 설정 온도예요.</span></p><Button variant="primary" disabled={c.locked || !temp.dirty} onClick={() => c.request('temperature.set', { celsius: temp.value })}>온도 적용</Button></div>
      </div><div className="compact-art"><WineArt lit={(c.device?.state.light?.brightness_percent || 0) > 0} /></div></div><InlineError message={c.error} />
    </section>
    <section className="card light-control-card"><div className="section-heading"><div><span className="overline">SET THE MOOD</span><h2>공간을 비추는 조명</h2></div><span className="round-icon"><Lightbulb size={21} /></span></div><div className="brightness-heading"><span>조명 밝기</span><strong>{c.device?.state.light?.brightness_percent == null ? '—' : light.value}<small>%</small></strong></div>
      <div className="brightness-range"><Lightbulb size={20} /><input className="range" type="range" min="0" max="100" step="10" aria-label="조명 밝기" value={light.value} disabled={c.locked} onChange={e => light.set(Number(e.target.value))} /><Sun size={23} /></div><div className="light-presets">{[0, 30, 70, 100].map(v => <button key={v} className={light.value === v ? 'selected' : ''} disabled={c.locked} onClick={() => light.set(v)}>{v === 0 ? '꺼짐' : `${v}%`}</button>)}</div><div className="course-apply"><p className="field-hint">밝기를 적용하면 예약 조명 대신<br />선택한 밝기를 계속 유지해요. 0%는 꺼짐이에요.</p><Button variant="primary" disabled={c.locked || !light.dirty} onClick={() => c.request('light.set', { brightness_percent: light.value })}>밝기 적용</Button></div>
    </section>
  </div><aside className="control-aside"><section className="card wine-status-card"><span className="overline">A QUIET PLACE FOR WINE</span><h2>한결같이, 좋은 상태로</h2><div className="room-status"><span className="room-status-mark"><WineIcon size={32} strokeWidth={1.3} /></span><strong>{c.device?.state.room_condition?.label || '상태 확인 중'}</strong><p>{c.device?.state.door === 'closed' ? '문이 닫혀 있어요.' : c.device?.state.door === 'open' ? '문이 열려 있어요.' : '문 상태를 확인하고 있어요.'}</p></div><div className="status-detail"><span>설정 온도</span><strong>{numeric(c.device?.state.target_temperature_c)}°C</strong></div><div className="status-detail"><span>조명 모드</span><strong>{MODES[mode || ''] || '확인 중'}</strong></div><div className="status-detail"><span>패널 잠금</span><strong>{c.device?.state.display_locked == null ? '확인 중' : c.device.state.display_locked ? '잠김' : '잠금 해제'}</strong></div></section><section className="aside-note"><CalendarClock size={24} /><h3>시간에 맞춰 켜지는 빛</h3><p>조명 예약에서 원하는 시간을 정해 보세요.<br />매일 같은 시간에 공간을 밝혀줘요.</p></section></aside></div>;
}

export function SchedulePanel({ compact = false }: { compact?: boolean }) {
  const c = useControl('winecellar');
  const { resetUi } = useSpace();
  function openEdit(value: LightSchedule | 'new') { resetUi('wine.schedule.form.'); setEdit(value); }
  const resource = useResource<Schedules>('/devices/winecellar/light-schedules', 'winecellar:light_schedules');
  const data = resource.data;
  const pageSize = usePageSize(compact ? 2 : 5, compact ? 1 : 5);
  const pagination = usePage(data?.items || [], pageSize, 'pages.wine.schedule');
  const [edit, setEdit] = useSharedState<LightSchedule | 'new' | null>('wine.schedule.edit', null);
  const [deleting, setDeleting] = useSharedState<LightSchedule | null>('wine.schedule.deleting', null);
  const [deleteId, setDeleteId] = useSharedState<string | null>('wine.schedule.deleteId', null);
  const result = c.commands.find(v => v.request_id === deleteId);
  useEffect(() => { if (result?.status === 'confirmed') { setDeleting(null); setDeleteId(null); } }, [result?.status]);
  return <div className="control-columns"><div className="control-primary"><section className="card schedule-card"><div className="section-heading"><div><span className="overline">LIGHT, ON YOUR TIME</span><h2>조명 예약</h2><p>우리 공간의 리듬에 맞춰, 매일 반복돼요.</p></div><Button variant="primary" disabled={c.locked || !data || data.items.length >= 5} onClick={() => openEdit('new')}><Plus size={18} />예약 추가</Button></div>
    <div className="mode-options" role="group" aria-label="조명 모드">{Object.entries(MODES).map(([key, label]) => <button key={key} aria-pressed={data?.mode === key} className={data?.mode === key ? 'selected' : ''} disabled={c.locked || !data || (key === 'scheduled' && !data.items.length)} onClick={() => c.request('light_mode.set', { mode: key })}>{key === 'scheduled' ? <CalendarClock size={18} /> : <Lightbulb size={18} />}{label}</button>)}</div>
    {data?.items.length ? <div className="schedule-list">{pagination.items.map(item => <div className="schedule-item" key={item.id}><span className="schedule-icon"><Clock3 size={23} /></span><div className="schedule-time"><strong>{item.start_time}<span>—</span>{item.end_time}</strong><small>매일 반복{item.end_time < item.start_time ? ' · 다음 날 종료' : ''}</small></div><span className="schedule-brightness"><Sun size={16} />{item.brightness_percent}%</span><button className="icon-button" aria-label={`${item.start_time} 예약 수정`} disabled={c.locked} onClick={() => openEdit(item)}><Pencil size={18} /></button><button className="icon-button" aria-label={`${item.start_time} 예약 삭제`} disabled={c.locked} onClick={() => setDeleting(item)}><Trash2 size={18} /></button></div>)}</div> : <ResourceMessage loading={resource.loading} error={resource.error} empty="아직 조명 예약이 없어요" retry={resource.refresh} />}
    <PageControls {...pagination} label="조명 예약" />
    <div className="list-footer"><span>{data?.items.length || 0} / 5개 예약</span><p>예약을 저장하거나 삭제하면 조명이 예약 모드로 바뀝니다.</p></div><InlineError message={c.error || (resource.error && data ? '예약 목록을 갱신하지 못해 마지막으로 확인한 값을 표시합니다.' : null)} /></section></div><aside className="control-aside"><section className="aside-note"><Sun size={26} /><h3>불빛에도, 생활의 리듬을</h3><p>예약은 최대 5개까지 저장할 수 있어요. 예약을 잠시 사용하지 않으려면 조명 모드를 꺼짐으로 바꿔 주세요.</p><small>기준 시간: 대한민국</small></section></aside>
    {edit && <ScheduleDialog initial={edit === 'new' ? undefined : edit} onClose={() => setEdit(null)} />}
    {deleting && <Modal title="조명 예약을 삭제할까요?" onClose={() => setDeleting(null)}><p className="modal-description">매일 {deleting.start_time}–{deleting.end_time} 예약을 삭제합니다.</p><InlineError message={result?.status === 'failed' || result?.status === 'uncertain' ? result.error?.message || '현재 예약 목록을 확인해 주세요.' : c.error} /><div className="modal-actions"><Button onClick={() => setDeleting(null)} disabled={c.busy}>취소</Button><Button variant="danger" disabled={c.locked || result?.status === 'uncertain'} onClick={() => setDeleteId(c.request('light_schedule.delete', { schedule_id: deleting.id }))}>예약 삭제</Button></div></Modal>}
  </div>;
}
function ScheduleDialog({ initial, onClose }: { initial?: LightSchedule; onClose: () => void }) {
  const c = useControl('winecellar');
  const [start, setStart] = useSharedState('wine.schedule.form.start', initial?.start_time || '09:00');
  const [end, setEnd] = useSharedState('wine.schedule.form.end', initial?.end_time || '18:00');
  const [brightness, setBrightness] = useSharedState('wine.schedule.form.brightness', initial?.brightness_percent || 30);
  const [id, setId] = useSharedState<string | null>('wine.schedule.form.requestId', null);
  const [error, setError] = useSharedState<string | null>('wine.schedule.form.error', null);
  const result = c.commands.find(v => v.request_id === id);
  useEffect(() => { if (result?.status === 'confirmed') onClose(); }, [result?.status]);
  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(start) || !/^([01]\d|2[0-3]):[0-5]\d$/.test(end) || start === end) { setError('시작과 종료 시간을 다르게 입력해 주세요.'); return; }
    setError(null);
    setId(c.request('light_schedule.save', { ...(initial ? { id: initial.id } : {}), start_time: start, end_time: end, brightness_percent: brightness }));
  }
  return <Modal title={initial ? '조명 예약 수정' : '새로운 조명 예약'} onClose={onClose}><form onSubmit={submit}><div className="form-grid"><label className="field"><span>시작 시간</span><input type="time" aria-label="시작 시간" value={start} onChange={e => setStart(e.target.value)} required disabled={c.busy} /></label><label className="field"><span>종료 시간</span><input type="time" aria-label="종료 시간" value={end} onChange={e => setEnd(e.target.value)} required disabled={c.busy} /></label></div>{end < start && <p className="field-hint">종료 시간은 다음 날이에요.</p>}<label className="field"><span>조명 밝기 <strong>{brightness}%</strong></span><input className="range" aria-label="예약 조명 밝기" type="range" min="10" max="100" step="10" value={brightness} disabled={c.busy} onChange={e => setBrightness(Number(e.target.value))} /></label><p className="fine-print">매일 반복되는 예약이에요. 저장하면 조명이 예약 모드로 바뀝니다.</p><InlineError message={error || c.error || (['failed', 'uncertain'].includes(result?.status || '') ? result?.error?.message || null : null)} /><div className="modal-actions"><Button onClick={onClose} disabled={c.busy}>취소</Button><Button type="submit" variant="primary" disabled={c.locked || result?.status === 'uncertain'} busy={Boolean(id && result && ['queued', 'executing'].includes(result.status))}>{c.busy ? '예약 적용 중' : '예약 저장'}</Button></div></form></Modal>;
}
