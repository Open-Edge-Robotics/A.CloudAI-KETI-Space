import { Activity, ArrowUpRight, Check, Clock3, Footprints, Sparkles, Wine as WineIcon, Zap } from 'lucide-react';
import { ShoeArt, WineArt } from './DeviceArt';
import { useResource, useSpace } from './context';
import { COMMANDS, COURSES, MODES, PHASES, STATUS, numeric } from './labels';
import { Empty, Pill } from './ui';
import type { Compartment, Device, Energy, Wine } from './types';

const WINE_CONDITION_COLORS: Record<string, string> = {
  GOOD: 'good', HIGH: 'high', VERYHIGH: 'very-high', LOW: 'low',
  STABLIZING: 'stabilizing', SENSOR_ERROR: 'sensor-error', OFF: 'off',
  UNCERTAIN: 'unknown', IGNORE: 'unknown',
};

export function DeviceBadge({ device }: { device?: Device }) {
  if (!device || device.online == null) return <Pill>확인 중</Pill>;
  if (device.stale) return <Pill tone="amber">상태 확인 필요</Pill>;
  if (!device.online) return <Pill tone="neutral">오프라인</Pill>;
  if (device.state.error) return <Pill tone="red">기기 확인 필요</Pill>;
  if (device.id === 'shoecare' && device.state.operation === 'running') return <Pill tone="green">운전 중</Pill>;
  return <Pill tone="green">연결됨</Pill>;
}
export function ShoeTitle({ device }: { device?: Device }) {
  const s = device?.state;
  return <>{s?.power === 'off' ? '전원 꺼짐' : s?.operation === 'running' ? '운전 중' : s?.operation === 'paused' ? '일시정지' : s?.power === 'on' ? '대기 중' : '상태 확인 중'}</>;
}

const WINE_MIN_C = 5;
const WINE_MAX_C = 18;

function remainingPercent(compartment?: Compartment, scaleMinutes?: number | null) {
  const remaining = compartment?.remaining_minutes;
  const initial = scaleMinutes === undefined ? compartment?.initial_minutes : scaleMinutes;
  return remaining != null && Number.isFinite(remaining) && remaining >= 0 && initial != null && Number.isFinite(initial) && initial > 0
    ? Math.max(0, Math.min(100, remaining / initial * 100)) : undefined;
}

function DialScale({ percent, segments }: { percent?: number; segments?: { percent?: number; tone: string }[] }) {
  const ranges = (segments ?? [{ percent, tone: '' }])
    .filter((range): range is { percent: number; tone: string } => range.percent != null)
    .sort((a, b) => a.percent - b.percent);
  return <g aria-hidden="true">
    <path className="dial-rim" d="M 15.35 84.65 A 49 49 0 1 1 84.65 84.65" />
    <circle className="dial-center" cx="50" cy="50" r="35" />
    <g className="dial-scale">{Array.from({ length: 55 }, (_, i) => {
      const range = ranges.find(value => value.percent > 0 && i / 54 * 100 <= value.percent);
      return <line key={i} className={`dial-tick ${i % 3 === 0 ? 'major' : ''} ${range ? `lit ${range.tone}` : ''}`} x1="50" x2="50" y1="6" y2={i % 3 === 0 ? 12 : 10} transform={`rotate(${-135 + i * 5} 50 50)`} />;
    })}</g>
  </g>;
}

function CountdownRing({ compartment, label, radius, tone, scaleMinutes }: { compartment?: Compartment; label: string; radius: number; tone: string; scaleMinutes?: number | null }) {
  const remaining = compartment?.remaining_minutes;
  const percent = remainingPercent(compartment, scaleMinutes);
  const known = percent != null;
  return <g className={`countdown-ring ${tone}`} role="progressbar" aria-label={`${label} 남은 시간`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent == null ? undefined : Math.round(percent)} aria-valuetext={remaining != null && remaining >= 0 ? `${remaining}분 남음${known ? '' : ', 전체 시간 확인 중'}` : '남은 시간 확인 중'}>
    {percent != null && <path className="dial-pointer" d={`M 47.8 ${50 - radius - 3} L 50 ${50 - radius + 1} L 52.2 ${50 - radius - 3} Z`} transform={`rotate(${-135 + percent / 100 * 270} 50 50)`} />}

  </g>;

}

function ShoeCountdown({ upper, lower, dual }: { upper?: Compartment; lower?: Compartment; dual: boolean }) {
  const durations = [upper?.initial_minutes, lower?.initial_minutes];
  const sharedMinutes = dual
    ? durations.every(value => value != null && Number.isFinite(value) && value >= 0) ? Math.max(...durations.map(value => value!)) : null
    : undefined;
  const upperPercent = remainingPercent(upper, sharedMinutes);
  const lowerPercent = remainingPercent(lower, sharedMinutes);
  return <div className={`shoe-countdown ${dual ? 'dual' : ''}`} data-scale-minutes={(sharedMinutes === undefined ? upper?.initial_minutes : sharedMinutes) ?? ''}>
    <div className="countdown-circle">
      <svg className="countdown-rings" viewBox="0 0 100 100">
        <DialScale percent={upperPercent} segments={dual ? [{ percent: upperPercent, tone: 'upper' }, { percent: lowerPercent, tone: 'lower' }] : undefined} />
        <CountdownRing compartment={upper} label={dual ? '상단' : '상하단'} radius={46} tone="upper" scaleMinutes={sharedMinutes} />
        {dual && <CountdownRing compartment={lower} label="하단" radius={46} tone="lower" scaleMinutes={sharedMinutes} />}
      </svg>
      <div className="countdown-art"><ShoeArt active /></div>
    </div>

  </div>;
}

function WineDial({ device }: { device?: Device }) {
  const temperature = device?.state.target_temperature_c;
  const known = device?.online === true && !device.stale && temperature != null && Number.isFinite(temperature) && temperature >= WINE_MIN_C && temperature <= WINE_MAX_C;
  const percent = known ? (temperature - WINE_MIN_C) / (WINE_MAX_C - WINE_MIN_C) * 100 : undefined;
  return <div className="shoe-countdown wine-dial" data-temperature={temperature ?? ''}>
    <div className="countdown-circle">
      <svg className="countdown-rings" viewBox="0 0 100 100" role="img" aria-label={`설정 온도 ${numeric(temperature)}도, 최저 ${WINE_MIN_C}도, 최고 ${WINE_MAX_C}도`}>
        <DialScale percent={percent} />
        {percent != null && <path className="dial-pointer wine-pointer" d="M 47.8 1 L 50 5 L 52.2 1 Z" transform={`rotate(${-135 + percent / 100 * 270} 50 50)`} />}
      </svg>
      <div className="countdown-art"><WineArt lit={(device?.state.light?.brightness_percent || 0) > 0} /></div>
      <div className="dial-limits"><span>{WINE_MIN_C}°C</span><span>{WINE_MAX_C}°C</span></div>
    </div>
  </div>;
}

export function Dashboard() {
  const { devices, commands } = useSpace();
  const shoe = devices.find(d => d.id === 'shoecare');
  const wine = devices.find(d => d.id === 'winecellar');
  const shoeEnergy = useResource<Energy>('/devices/shoecare/energy', 'shoecare:energy', 60000);
  const wineEnergy = useResource<Energy>('/devices/winecellar/energy', 'winecellar:energy', 60000);
  const collection = useResource<Wine[]>('/devices/winecellar/wines', 'winecellar:wines');
  const sum = (value: Energy | null) => value?.items.some(v => v.consumption != null) ? value.items.reduce((s, v) => s + (v.consumption || 0), 0) : null;
  const sums = [sum(shoeEnergy.data), sum(wineEnergy.data)];
  const max = Math.max(...sums.map(v => v || 0), 1);
  const shoeStateKnown = shoe?.online === true && !shoe.stale && !shoe.state.error;
  const poweredOff = shoeStateKnown && shoe?.state.power === 'off';
  const running = shoeStateKnown && shoe?.state.power === 'on' && shoe.state.operation === 'running';
  const standby = shoeStateKnown && shoe?.state.power === 'on' && shoe.state.operation === 'idle';
  const wineCondition = wine?.online === true && !wine.stale
    ? WINE_CONDITION_COLORS[wine.state.room_condition?.raw_code || ''] || 'unknown'
    : 'unknown';
  const upper = shoe?.state.upper;
  const lower = shoe?.state.lower;
  const count = collection.data?.reduce((s, w) => s + (w.empty ? 0 : w.count || 0), 0);
  return <>
    <section className="device-grid">
      <article className={`hero-device shoe-hero ${running ? 'active' : ''} ${poweredOff ? 'powered-off' : ''} ${standby ? 'standby' : ''}`}>
        <div className="device-heading"><div className="device-name"><span className="device-icon"><Footprints size={23} strokeWidth={1.6} /></span><div><span className="overline">SHOE CARE</span><h2>슈케어</h2></div></div>{poweredOff ? <Pill tone="neutral">전원 꺼짐</Pill> : <DeviceBadge device={shoe} />}</div>
        <div className="hero-device-body">{running ? <ShoeCountdown upper={upper} lower={lower} dual={shoe?.state.dual_care === true} /> : <>
          {!poweredOff && !standby && <div className="hero-copy"><h3><ShoeTitle device={shoe} /></h3></div>}
          {standby ? <div className="shoe-countdown standby-dial"><div className="countdown-circle">
            <svg className="countdown-rings" viewBox="0 0 100 100" aria-hidden="true"><circle className="dial-rim" cx="50" cy="50" r="44" /></svg>
            <div className="countdown-art"><ShoeArt /></div>
          </div></div> : <div className="art-scene"><div className="art-orbit" /><ShoeArt /></div>}
        </>}</div>
        {!poweredOff && <div className={`compartment-strip ${shoe?.state.dual_care === true ? '' : 'single-compartment'}`}>
          <div><span>{shoe?.state.dual_care === true ? '상단' : shoe?.state.dual_care === false ? '모드' : '케어 설정 확인 중'}</span><strong>{shoe?.state.dual_care == null ? '확인 중' : upper?.course ? COURSES[upper.course]?.name || '확인 중' : '—'}</strong>{running && <small className="compartment-time running-title"><b>{numeric(upper?.remaining_minutes)}</b>분 남음</small>}</div>
          {shoe?.state.dual_care === true && <div><span>하단</span><strong>{lower?.course ? COURSES[lower.course]?.name || '확인 중' : '—'}</strong>{running && <small className="compartment-time running-title"><b>{numeric(lower?.remaining_minutes)}</b>분 남음</small>}</div>}
        </div>}

      </article>
      <article className={`hero-device wine-hero condition-${wineCondition}`}>
        <div className="device-heading"><div className="device-name"><span className="device-icon"><WineIcon size={24} strokeWidth={1.6} /></span><div><span className="overline">WINE CELLAR</span><h2>와인셀러</h2></div></div><DeviceBadge device={wine} /></div>
        <div className="hero-device-body"><WineDial device={wine} /></div>
        <div className="compartment-strip"><div><span>나의 컬렉션</span><strong>{collection.error ? '목록 확인 필요' : count == null ? '불러오는 중' : `${count}병 보관 중`}</strong></div><div><span>공간 조명</span><div className="light-summary"><strong>{MODES[wine?.state.light?.mode || ''] || '확인 중'}</strong>{wine?.state.light?.brightness_percent != null && <small aria-label={`밝기 ${numeric(wine.state.light.brightness_percent)}%`}>{numeric(wine.state.light.brightness_percent)}%</small>}</div></div></div>
      </article>
    </section>
    <section className="dashboard-bottom">
      {(['스탠바이미', '무드메이트'] as const).map((name, index) => <article className="card display-device-card" key={name} aria-label={`${name} 연결됨`}>
        <div className="display-device-copy"><span className="overline">{index === 0 ? 'STANBYME' : 'MOODMATE'}</span><h2>{name}</h2><Pill tone="green">연결됨</Pill></div>
        <svg className="display-device-art" viewBox="0 0 120 140" fill="none" aria-hidden="true">{index === 0 ? <>
          <ellipse cx="62" cy="130" rx="35" ry="6" fill="#005f9f" opacity=".09" />
          <path d="M62 70v52" stroke="#a9b9c3" strokeWidth="7" /><ellipse cx="62" cy="124" rx="29" ry="7" fill="#d9e3e9" />
          <rect x="17" y="11" width="86" height="66" rx="7" fill="#f6fafc" stroke="#afc6d5" strokeWidth="3" /><rect x="22" y="16" width="76" height="56" rx="4" fill="#d4eaf5" /><path d="m22 63 24-25 19 14 15-19 18 39H22Z" fill="#65cdf3" opacity=".5" />
        </> : <>
          <ellipse cx="63" cy="130" rx="35" ry="6" fill="#005f9f" opacity=".09" />
          <ellipse cx="63" cy="126" rx="23" ry="5" fill="#acb2b2" />
          <ellipse cx="63" cy="123" rx="23" ry="5" fill="#f0f0e8" stroke="#c6cece" strokeWidth="1" />
          <path d="M63 42v80" stroke="#c3cbca" strokeWidth="5" /><path d="M62 42v80" stroke="#f3f3eb" strokeWidth="3" />
          <rect x="59" y="113" width="8" height="11" rx="2" fill="#e7e9e0" />
          <path d="M43 29h38q2 0 3 3l2 5q1 5-5 7H43q-6-2-5-7l2-5q1-3 3-3Z" fill="#e4e9e0" stroke="#b5c2c0" strokeWidth="1" />
          <path d="M43 30h38M44 42h36" stroke="#c4cec7" strokeWidth="1" strokeLinecap="round" />
          <rect x="56" y="32" width="12" height="9" rx="3" fill="#566b75" />
          <circle cx="62" cy="36.5" r="3" fill="#65cdf3" />
          <circle cx="61.2" cy="35.7" r="1" fill="#e4f8ff" />
        </>}</svg>
      </article>)}
      <article className="card energy-card"><div className="section-heading"><div><span className="overline">MINDFUL ENERGY</span><h2>이번 달 전력 사용</h2></div><span className="round-icon"><Zap size={19} /></span></div>
        <div className="energy-rows">{[shoeEnergy, wineEnergy].map((resource, i) => <div className="energy-row" key={i}><div className="energy-row-label"><span>{i === 0 ? '슈케어' : '와인셀러'}</span><strong>{sums[i] == null ? '—' : (sums[i]! / 1000).toFixed(2)}<small>kWh</small></strong></div><div className="energy-track"><span className={i === 0 ? 'shoe' : 'wine'} style={{ width: `${sums[i] == null ? 0 : Math.max(sums[i]! > 0 ? 2 : 0, sums[i]! / max * 100)}%` }} /></div>{resource.error && <small className="muted">기록 연결을 확인하고 있어요</small>}</div>)}</div>
      </article>
      <article className="card activity-card"><div className="section-heading"><div><span className="overline">IN SYNC</span><h2>공간의 소식</h2></div><span className="round-icon"><Activity size={19} /></span></div>
        {commands.length ? <div className="activity-list">{commands.slice(0, 1).map(command => <div className="activity-item" key={command.request_id}><span className={`activity-dot ${command.status}`}>{command.status === 'confirmed' ? <Check size={13} /> : <Clock3 size={13} />}</span><div><strong>{COMMANDS[command.action || ''] || '기기 요청'}</strong><span>{STATUS[command.status]}</span></div><small>{command.device_id === 'shoecare' ? '슈케어' : command.device_id === 'winecellar' ? '와인셀러' : '공간'}</small></div>)}</div> : <div className="quiet-state"><span className="quiet-spark"><Sparkles size={25} strokeWidth={1.2} /></span><div><p>기기의 새로운 소식이 여기에 표시돼요.</p></div></div>}
      </article>
    </section>
  </>;
}
