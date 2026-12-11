import { ConciergeServiceIcon } from './ConciergeServiceIcon';
import { useEffect, useRef, useState } from 'react';
import { BellRing, Check, Volume2 } from 'lucide-react';
import { conciergeApi, requestLabels, type ConciergeRequest } from './concierge-api';

export function ConciergeClient() {
  const [requests, setRequests] = useState<ConciergeRequest[]>([]);
  const [connected, setConnected] = useState(false);
  const [sound, setSound] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const audio = useRef<AudioContext | null>(null);
  const pending = useRef(false);
  const active = useRef(false);
  const lastAlarm = useRef(0);
  function ring() {
    const context = audio.current;
    if (!context || context.state !== 'running') return;
    for (let i = 0; i < 3; i++) {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const start = context.currentTime + i * 0.3;
      oscillator.frequency.value = i === 1 ? 880 : 660;
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(0.18, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.23);
      oscillator.connect(gain); gain.connect(context.destination);
      oscillator.start(start); oscillator.stop(start + 0.25);
      oscillator.onended = () => { oscillator.disconnect(); gain.disconnect(); };
    }
  }
  useEffect(() => {
    document.title = '컨시어지 수신 · KETI Space';
    let previous = new Set<string>();
    let stopped = false;
    let socket: WebSocket | null = null;
    let attempts = 0;
    let lastMessage = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();
    function checkSession() {
      void fetch('/auth/session', { cache: 'no-store', signal: controller.signal })
        .then(response => { if (!stopped && response.status === 401) location.replace('/auth/login'); })
        .catch(() => { /* The socket retries after network recovery. */ });
    }
    function connect() {
      if (stopped) return;
      const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:';
      const current = new WebSocket(`${scheme}//${location.host}/api/v1/concierge/ws`);
      socket = current;
      lastMessage = Date.now();
      current.onmessage = event => {
        if (stopped || socket !== current) return;
        lastMessage = Date.now();
        try {
          const message = JSON.parse(event.data);
          current.send('ping');
          if (message.type === 'heartbeat') return;
          if (message.type !== 'concierge.requests' || !Array.isArray(message.data)) throw new Error();
          const items: ConciergeRequest[] = message.data;
          items.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
          setRequests(items); setConnected(true); attempts = 0;
          pending.current = items.length > 0;
          if (items.some(item => !previous.has(item.id)) && active.current) { ring(); lastAlarm.current = Date.now(); }
          previous = new Set(items.map(item => item.id));
        } catch { current.close(); }
      };
      current.onerror = () => current.close();
      current.onclose = () => {
        if (stopped || socket !== current) return;
        setConnected(false);
        checkSession();
        timer = setTimeout(connect, Math.min(15000, 1000 * 2 ** Math.min(attempts++, 4)));
      };
    }
    checkSession();
    connect();
    const sessionTimer = setInterval(checkSession, 60 * 60 * 1000);
    const alarm = setInterval(() => {
      if (socket && Date.now() - lastMessage > 45000) socket.close();
      if (active.current && pending.current && Date.now() - lastAlarm.current >= 8000) { ring(); lastAlarm.current = Date.now(); }
    }, 1000);
    return () => {
      stopped = true;
      controller.abort();
      socket?.close();
      clearTimeout(timer);
      clearInterval(alarm);
      clearInterval(sessionTimer);
      audio.current?.close();
    };
  }, []);
  async function toggleSound() {
    if (sound) { active.current = false; setSound(false); return; }
    try {
      audio.current ??= new AudioContext();
      await audio.current.resume();
      if (audio.current.state !== 'running') throw new Error();
      active.current = true; setSound(true); setError(''); ring(); lastAlarm.current = Date.now();
    } catch { setError('알림음을 켜지 못했습니다. 브라우저의 소리 재생 권한을 확인해 주세요.'); }
  }
  async function acknowledge(id: string) {
    setBusy(id);
    try {
      await conciergeApi(`/${id}/acknowledge`, {});
      setError('');
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(null); }
  }
  return <main className={`concierge-inbox ${requests.length ? 'has-requests' : ''}`}>
    <header className="concierge-inbox-header"><div><h1><BellRing /> 컨시어지 수신</h1><p>{connected ? '실시간 수신 중' : '서버 연결 확인 중 · 표시된 요청이 최신이 아닐 수 있습니다'}</p></div>
      <button className="concierge-sound" onClick={toggleSound} aria-pressed={sound}><Volume2 size={20} />{sound ? '알림음 켜짐' : '알림음 켜기'}</button>
    </header>
    {!sound && <p className="concierge-sound-hint">소리 알림을 받으려면 ‘알림음 켜기’를 한 번 눌러 주세요. 미확인 요청이 있으면 8초마다 울립니다.</p>}
    {error && <p role="alert">{error}</p>}
    <h2>미확인 요청 <span>{requests.length}</span></h2>
    <div className="concierge-request-list" aria-live="polite">
      {requests.map(item => <article className={`concierge-request request-${item.kind}`} key={item.id}>
        <span className="concierge-request-icon"><ConciergeServiceIcon kind={item.kind} /></span><div><strong>{item.room}호</strong><h3>{requestLabels[item.kind] || item.kind}</h3><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('ko-KR')}</time></div>
        <button disabled={busy !== null || !connected} onClick={() => acknowledge(item.id)}><Check size={20} />{busy === item.id ? '확인 중…' : '요청 확인'}</button>
      </article>)}
      {requests.length === 0 && <p className="concierge-empty">{connected ? '새 요청을 기다리고 있습니다.' : '요청 목록을 불러오는 중입니다.'}</p>}
    </div>
  </main>;
}
