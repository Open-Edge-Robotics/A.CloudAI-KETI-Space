import { useEffect, useRef, type ReactNode, type ButtonHTMLAttributes } from 'react';
import { AlertCircle, Check, ChevronDown, LoaderCircle, X } from 'lucide-react';

export function Button({ children, variant = 'secondary', className = '', busy = false, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger'; busy?: boolean }) {
  return <button type="button" className={`button ${variant} ${className}`} {...props} disabled={props.disabled || busy}>
    {busy && <LoaderCircle size={18} className="spin" />}{children}
  </button>;
}
export function Pill({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'green' | 'amber' | 'neutral' | 'red' }) {
  return <span className={`pill ${tone}`}><i />{children}</span>;
}
export function Toggle({ label, checked, disabled, onChange, description }: { label: string; checked: boolean | null | undefined; disabled?: boolean; onChange: (value: boolean) => void; description?: string }) {
  return <div className="toggle-row"><div><strong>{label}</strong>{description && <p>{description}</p>}</div>
    <button className={`toggle ${checked ? 'on' : ''}`} type="button" role="switch" aria-label={label} aria-checked={Boolean(checked)} disabled={disabled || checked == null} onClick={() => onChange(!checked)}><span /></button>
  </div>;
}
export function Select({ label, value, onChange, children, disabled }: { label: string; value: string | number; onChange: (value: string) => void; children: ReactNode; disabled?: boolean }) {
  return <label className="field"><span>{label}</span><span className="select-wrap"><select aria-label={label} value={value} disabled={disabled} onChange={e => onChange(e.target.value)}>{children}</select><ChevronDown size={17} /></span></label>;
}
export function Empty({ title, description, icon }: { title: string; description?: string; icon?: ReactNode }) {
  return <div className="empty">{icon && <span className="empty-icon">{icon}</span>}<strong>{title}</strong>{description && <p>{description}</p>}</div>;
}
export function ResourceMessage({ loading, error, empty, retry }: { loading: boolean; error: string | null; empty: string; retry: () => void }) {
  if (loading) return <div className="loading-line"><LoaderCircle size={18} className="spin" />불러오는 중</div>;
  if (error) return <div className="resource-error"><AlertCircle size={18} /><span>{error}</span><button onClick={retry}>다시 시도</button></div>;
  return <Empty title={empty} />;
}
export function Modal({ title, children, onClose, wide = false }: { title: string; children: ReactNode; onClose: () => void; wide?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    ref.current?.querySelector<HTMLElement>('input,button,select,textarea')?.focus();
    const key = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeRef.current();
      if (event.key !== 'Tab') return;
      const nodes = Array.from(ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]') || []);
      if (!nodes.length) return;
      if (event.shiftKey && document.activeElement === nodes[0]) { event.preventDefault(); nodes[nodes.length - 1].focus(); }
      if (!event.shiftKey && document.activeElement === nodes[nodes.length - 1]) { event.preventDefault(); nodes[0].focus(); }
    };
    document.addEventListener('keydown', key);
    return () => { document.body.style.overflow = overflow; document.removeEventListener('keydown', key); previous?.focus(); };
  }, []);
  return <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div ref={ref} className={`modal ${wide ? 'wide' : ''}`} role="dialog" aria-modal="true" aria-label={title}>
      <div className="modal-heading"><div><span className="eyebrow">KETI SPACE</span><h2>{title}</h2></div><button className="icon-button" aria-label="닫기" onClick={onClose}><X size={22} /></button></div>
      {children}
    </div>
  </div>;
}
export function InlineError({ message }: { message: string | null }) { return message ? <p role="alert" className="inline-error"><AlertCircle size={16} />{message}</p> : null; }
export function CheckOption({ label, selected, onClick }: { label: string; selected: boolean; onClick: () => void }) {
  return <button type="button" className={`check-option ${selected ? 'selected' : ''}`} onClick={onClick} aria-pressed={selected}><span>{label}</span><span className="checkbox">{selected && <Check size={14} />}</span></button>;
}
