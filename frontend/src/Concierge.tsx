import { ConciergeServiceIcon } from './ConciergeServiceIcon';
import { useRef, useState } from 'react';
import { uuid } from './client';
import { conciergeApi } from './concierge-api';

const services = [
  { label: '물 필요', kind: 'water' },
  { label: '수건 필요', kind: 'towel' },
  { label: '도움 필요', kind: 'help' },
];


export function Concierge() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const sending = useRef(false);
  const pending = useRef<{ id: string; kind: string } | null>(null);
  async function send(kind: string, label: string) {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    if (pending.current?.kind !== kind) pending.current = { id: uuid(), kind };
    try {
      await conciergeApi('', { ...pending.current, room: '107' });
      pending.current = null;
      setMessage(`107호 · ${label} 요청을 전송했습니다.`);
    } catch { setMessage('전송을 확인하지 못했습니다. 같은 버튼을 눌러 다시 시도해 주세요.'); }
    finally { sending.current = false; setBusy(false); }
  }
  return <section className="concierge-page" aria-labelledby="concierge-title">
    <h1 id="concierge-title">컨시어지 요청</h1>
    <p>107호</p>
    <div className="concierge-services">
      {services.map(({ label, kind }) => <button key={label} type="button" disabled={busy}
        className="concierge-service"
        onClick={() => send(kind, label)}>
        <ConciergeServiceIcon kind={kind} /><span>{label}</span>
      </button>)}
    </div>
    <p role="status">{busy ? '요청 전송 중…' : message}</p>
  </section>;
}
