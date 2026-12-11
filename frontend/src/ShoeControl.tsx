import { useEffect, useState } from 'react';
import { ArrowRight, CalendarClock, Check, ChevronDown, Clock3, Footprints, Pause, Play, Power, Sparkles, Square, Wind } from 'lucide-react';
import { useSpace } from './context';
import { useSharedState } from './shared-ui';
import { useControl } from './control-hooks';
import { COURSES, DRY_MINUTES, PHASES, numeric } from './labels';
import { Button, InlineError, Modal, Select, Toggle } from './ui';
import { ShoeArt } from './DeviceArt';
import { ShoeTitle } from './Dashboard';

type Part = 'upper' | 'lower';
export function ShoeControl({ view = 'all' }: { view?: string }) {
  const c = useControl('shoecare');
  const { patchUi } = useSpace();
  const s = c.device?.state;
  const powered = s?.power === 'on';
  const running = s?.operation === 'running';
  const paused = s?.operation === 'paused';
  const idle = s?.operation === 'idle' && powered;
  const [selectedPart] = useSharedState<Part>('shoe.part', 'upper');
  const part = s?.dual_care ? selectedPart : 'upper';
  useEffect(() => {
    if (s?.dual_care === false && selectedPart === 'lower') {
      patchUi({ 'shoe.part': 'upper', 'shoe.dirty': false, 'shoe.course': s.upper?.course || 'standard', 'shoe.dry': s.upper?.dry_minutes || 30 });
    }
  }, [s?.dual_care, selectedPart]);
  const current = s?.[part];
  const [course, setCourse] = useSharedState('shoe.course', current?.course || 'standard');
  const [dry, setDry] = useSharedState('shoe.dry', current?.dry_minutes || 30);
  const [dirty, setDirty] = useSharedState('shoe.dirty', false);
  const [confirm, setConfirm] = useSharedState<'power' | 'stop' | null>('shoe.confirm', null);
  const [stopPart, setStopPart] = useSharedState<'upper' | 'lower' | 'all'>('shoe.stopPart', 'all');
  useEffect(() => {
    if (!dirty) { setCourse(current?.course || 'standard'); setDry(current?.dry_minutes || 30); }
    else if (current?.course === course && (course !== 'timed_dry' || current?.dry_minutes === dry)) setDirty(false);
  }, [current?.course, current?.dry_minutes, dirty, course, dry]);
  function switchPart(next: Part) { patchUi({ 'shoe.part': next, 'shoe.dirty': false, 'shoe.course': s?.[next]?.course || 'standard', 'shoe.dry': s?.[next]?.dry_minutes || 30 }); }
  const allowed = !c.locked && idle && (part !== 'lower' || Boolean(s?.dual_care));
  function saveCourse() {
    c.request('course.set', { compartment: part, course, ...(course === 'timed_dry' ? { dry_minutes: dry } : {}) });
  }
  const phases = current?.phase_raw ? PHASES[current.phase_raw] || '코스 진행 중' : '준비 중';
  return <div className={`control-columns focused-control shoe-panel-${view}`}>
    <div className="control-primary">
      <section className="card operation-card">
        <div className="section-heading"><div><span className="overline">TODAY’S SHOE CARE</span><h2><ShoeTitle device={c.device} /></h2></div><button className={`power-button ${powered ? 'on' : ''}`} aria-label={powered ? '슈케어 전원 끄기' : '슈케어 전원 켜기'} disabled={c.locked || !c.supports('power.set')} onClick={() => powered && (running || paused) ? setConfirm('power') : c.request('power.set', { on: !powered })}><Power size={23} /></button></div>
        <div className="operation-body"><div><p className="muted">{powered ? running ? phases : paused ? '일시정지' : '대기' : '전원 꺼짐'}</p>
          <div className="operation-value">{running || paused ? <>{numeric(current?.remaining_minutes)}<span>분 남음</span></> : <><Sparkles size={31} strokeWidth={1.4} /><span className="idle-word">{powered ? '준비 완료' : '전원 꺼짐'}</span></>}</div>
          <div className="operation-buttons">
            {running ? <Button variant="primary" disabled={c.locked} onClick={() => c.request('operation.pause')}><Pause size={18} />일시정지</Button>
              : paused ? <Button variant="primary" disabled={c.locked} onClick={() => c.request('operation.resume')}><Play size={18} />이어서 케어</Button>
              : <Button variant="primary" disabled={c.locked || !powered || dirty || !(s?.upper?.course && s.upper.course !== 'none' || s?.dual_care && s.lower?.course && s.lower.course !== 'none')} onClick={() => c.request('operation.start')}><Play size={18} />케어 시작</Button>}
            {(running || paused) && <Button variant="ghost" disabled={c.locked} onClick={() => { setStopPart('all'); setConfirm('stop'); }}><Square size={15} />종료</Button>}
          </div>{dirty && <p className="field-hint">선택한 코스를 먼저 적용해 주세요.</p>}
        </div><div className="compact-art"><ShoeArt active={running} /></div></div>
        <InlineError message={c.error} />
      </section>
      <section className="card course-card">
        <div className="section-heading"><div><span className="overline">CARE YOUR WAY</span><h2>코스 선택</h2></div><span className="mini-label">{part === 'upper' ? '상단' : '하단'} 설정</span></div>
        {s?.dual_care && <div className="compartment-tabs" role="tablist" aria-label="슈케어 칸 선택"><button role="tab" aria-selected={part === 'upper'} onClick={() => switchPart('upper')}>상단 케어</button><button role="tab" aria-selected={part === 'lower'} onClick={() => switchPart('lower')}>하단 케어</button></div>}
        <div className="course-grid">{Object.entries(COURSES).filter(([key]) => key !== 'none' || s?.dual_care === true).map(([key, info]) => <button type="button" key={key} className={`course-option ${course === key ? 'selected' : ''}`} aria-pressed={course === key} disabled={!allowed} onClick={() => patchUi({ 'shoe.course': key, 'shoe.dirty': true })}>
          <span className="course-symbol">{key === 'none' ? '—' : ['dry', 'timed_dry'].includes(key) ? <Wind size={20} /> : <Footprints size={20} />}</span><span><strong>{info.name}</strong><small>{info.description}</small></span><span className="course-radio">{course === key && <Check size={12} />}</span>
        </button>)}</div>
        <div className="course-apply">{course === 'timed_dry' ? <Select label="건조 시간" value={dry} onChange={v => patchUi({ 'shoe.dry': Number(v), 'shoe.dirty': true })} disabled={!allowed}>{DRY_MINUTES.map(n => <option value={n} key={n}>{n}분</option>)}</Select> : <p className="muted">코스는 운전 전 대기 상태에서 바꿀 수 있어요.</p>}
          <Button variant="primary" disabled={!allowed || !dirty} onClick={saveCourse}>코스 적용<ArrowRight size={17} /></Button></div>
      </section>
    </div>
    <aside className="control-aside">
      <section className="card options-card"><span className="overline">A LITTLE EXTRA CARE</span><h2>듀얼·보관 설정</h2><Toggle label="듀얼케어" description="상단과 하단을 따로 케어해요" checked={s?.dual_care} disabled={c.locked || !idle} onChange={enabled => c.request('dual_care.set', { enabled })} /><Toggle label="보관 옵션" description="케어 종료 후 보관 운전" checked={s?.keeping?.enabled} disabled={c.locked || !powered} onChange={enabled => c.request('keeping.set', { enabled })} />
        <p className="fine-print">듀얼케어를 변경하면 각 칸의 코스가 바뀔 수 있어요. 변경 후 코스를 확인해 주세요.</p></section>
      <section className="card reservation-card"><div className="section-heading"><div><span className="overline">READY WHEN YOU ARE</span><h2>예약</h2></div><CalendarClock size={21} /></div><div className="reservation-number">{s?.reservation?.enabled ? numeric(s.reservation.reported_minutes) : '120'}<span>분</span></div><p>{s?.reservation?.enabled ? '기기에 표시된 예약 시간이에요.' : '120분 예약을 설정할 수 있어요.'}</p>
        <Button className="full-width" disabled={c.locked || !idle} onClick={() => c.request(s?.reservation?.enabled ? 'reservation.cancel' : 'reservation.set', s?.reservation?.enabled ? {} : { minutes: 120 })}>{s?.reservation?.enabled ? '예약 해제' : '예약 설정'}<Clock3 size={17} /></Button><p className="fine-print">예약 입력과 기기 표시 시간은 다를 수 있어요. 운전 중 예약을 해제하려면 먼저 종료해 주세요.</p></section>
      {(running || paused) && s?.dual_care && <section className="card stop-parts-card"><h2>칸별 케어 종료</h2><p className="muted">다른 칸의 케어는 유지할 수 있어요.</p><div className="split-buttons">{(['upper', 'lower'] as const).map(p => <Button key={p} disabled={c.locked || s[p]?.course === 'none' || s[p]?.stopped === true || s[p]?.phase_raw === 'END'} onClick={() => { setStopPart(p); setConfirm('stop'); }}>{p === 'upper' ? '상단' : '하단'} 종료</Button>)}</div></section>}
    </aside>
    {confirm && <Modal title={confirm === 'power' ? '전원을 끌까요?' : '케어를 종료할까요?'} onClose={() => setConfirm(null)}><p className="modal-description">{confirm === 'power' ? '진행 중인 케어가 중단됩니다.' : `${stopPart === 'all' ? '전체' : stopPart === 'upper' ? '상단' : '하단'} 케어를 종료합니다. 진행 중이면 먼저 일시정지한 뒤 종료해요.`}</p><div className="modal-actions"><Button onClick={() => setConfirm(null)}>계속 케어하기</Button><Button variant="danger" disabled={c.locked} onClick={() => { if (c.request(confirm === 'power' ? 'power.set' : 'operation.stop', confirm === 'power' ? { on: false } : { compartment: stopPart })) setConfirm(null); }}>종료하기</Button></div></Modal>}
  </div>;
}
