import { useEffect, useState } from 'react';
import { BottleWine, CalendarDays, ChevronDown, Minus, Pencil, Plus, Search, Star, Trash2, Wine as WineIcon } from 'lucide-react';
import { useSharedState } from './shared-ui';
import { useResource, useSpace } from './context';
import { PageControls, usePage } from './pagination';
import { useControl } from './control-hooks';
import { KIND, POSITION } from './labels';
import { Button, InlineError, Modal, ResourceMessage, Select, Toggle } from './ui';
import type { Wine } from './types';

export function Collection({ compact = false }: { compact?: boolean }) {
  const c = useControl('winecellar');
  const resource = useResource<Wine[]>('/devices/winecellar/wines', 'winecellar:wines');
  const { resetUi } = useSpace();
  function openEdit(value: Wine | 'new') { resetUi('wine.form.'); setEdit(value); }
  const [search, setSearch] = useSharedState('wine.collection.search', '');
  const [edit, setEdit] = useSharedState<Wine | 'new' | null>('wine.collection.edit', null);
  const [deleting, setDeleting] = useSharedState<Wine | null>('wine.collection.deleting', null);
  const [deleteId, setDeleteId] = useSharedState<string | null>('wine.collection.deleteId', null);
  const result = c.commands.find(v => v.request_id === deleteId);
  useEffect(() => { if (result?.status === 'confirmed') { setDeleting(null); setDeleteId(null); } }, [result?.status]);
  const items = resource.data?.filter(w => w.name.toLocaleLowerCase().includes(search.toLocaleLowerCase())) || [];
  const pagination = usePage(items, compact ? 2 : Math.max(1, items.length), 'pages.wine.collection');
  const count = resource.data?.reduce((sum, w) => sum + (w.empty ? 0 : w.count), 0);
  return <section className="card collection-card"><div className="section-heading"><div><span className="overline">A COLLECTION OF YOUR TASTE</span><h2>나의 와인 컬렉션</h2><p>{count == null ? '목록 확인 중' : `${count}병 보관 중`}</p></div><Button variant="primary" disabled={c.locked} onClick={() => openEdit('new')}><Plus size={18} />와인 등록</Button></div>
    <div className="collection-tools"><span className="mini-label">전체 {resource.data?.length || 0}종</span><label className="search-field"><Search size={18} /><input aria-label="와인 검색" placeholder="와인 이름 검색" value={search} onChange={e => setSearch(e.target.value)} /></label></div>
    {items.length ? <div className="wine-grid">{pagination.items.map(wine => <article className="wine-card" key={wine.id}><div className={`wine-bottle-art ${wine.kind || 'red'}`}><BottleWine size={83} strokeWidth={.9} /><span className="wine-kind-label">{KIND[wine.kind || ''] || '와인'}</span></div><div className="wine-card-copy"><div className="wine-card-meta"><span>{POSITION[wine.position || ''] || '보관 위치 확인 중'}</span><span>{wine.empty ? '보관 종료' : `${wine.count}병`}</span></div><h3 title={wine.name}>{wine.name}</h3><div className="wine-rating" aria-label={`평점 ${wine.rating || 0}점`}>{[1, 2, 3, 4, 5].map(n => <Star key={n} size={14} fill={n <= (wine.rating || 0) ? 'currentColor' : 'none'} />)}</div><p className="wine-notes">{wine.notes || '아직 남긴 메모가 없어요.'}</p><div className="wine-card-footer"><span><CalendarDays size={14} />{wine.saved_date}</span><div><button className="icon-button" aria-label={`${wine.name} 수정`} disabled={c.locked} onClick={() => openEdit(wine)}><Pencil size={17} /></button><button className="icon-button" aria-label={`${wine.name} 삭제`} disabled={c.locked} onClick={() => setDeleting(wine)}><Trash2 size={17} /></button></div></div></div></article>)}</div> : <ResourceMessage loading={resource.loading} error={resource.error} empty={search ? '검색한 와인이 없어요' : '첫 번째 와인을 등록해 보세요'} retry={resource.refresh} />}
    <PageControls {...pagination} label="와인 목록" />
    <InlineError message={c.error || (resource.error && resource.data ? '목록 갱신을 하지 못해 마지막으로 확인한 기록을 표시합니다.' : null)} />
    {edit && <WineDialog initial={edit === 'new' ? undefined : edit} onClose={() => setEdit(null)} />}
    {deleting && <Modal title="와인 기록을 삭제할까요?" onClose={() => setDeleting(null)}><p className="modal-description"><strong>{deleting.name}</strong> 기록을 삭제합니다. 삭제한 기록은 되돌릴 수 없어요.</p><InlineError message={['failed', 'uncertain'].includes(result?.status || '') ? result?.error?.message || null : c.error} /><div className="modal-actions"><Button onClick={() => setDeleting(null)} disabled={c.busy}>취소</Button><Button variant="danger" disabled={c.locked || result?.status === 'uncertain'} onClick={() => setDeleteId(c.request('wine.delete', { wine_id: deleting.id }))}>기록 삭제</Button></div></Modal>}
  </section>;
}
function WineDialog({ initial, onClose }: { initial?: Wine; onClose: () => void }) {
  const c = useControl('winecellar');
  const defaults = { name: initial?.name || '', kind: initial?.kind || 'red', position: initial?.position || 'all',
    saved_date: initial?.saved_date || new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10),
    count: initial?.count || 1, rating: initial?.rating || 0, notes: initial?.notes || '', empty: initial?.empty || false, opened: initial?.opened || false };
  const [form, setForm] = useSharedState('wine.form.values', defaults);
  const [step, setStep] = useSharedState('wine.form.step', 0);
  const [id, setId] = useSharedState<string | null>('wine.form.requestId', null);
  const [error, setError] = useSharedState<string | null>('wine.form.error', null);
  const result = c.commands.find(v => v.request_id === id);
  useEffect(() => { if (result?.status === 'confirmed') onClose(); }, [result?.status]);
  function change<K extends keyof typeof form>(key: K, value: typeof form[K]) { setForm(f => ({ ...f, [key]: value })); }
  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!form.name.trim() || !Number.isInteger(form.count) || form.count < 1) { setError('와인 이름과 1병 이상의 수량을 입력해 주세요.'); return; }
    const fields = { ...form, name: form.name.trim() };
    const params: Record<string, unknown> = initial ? { id: initial.id } : fields;
    if (initial) for (const key of Object.keys(fields) as (keyof typeof fields)[]) if (fields[key] !== defaults[key]) params[key] = fields[key];
    if (initial && Object.keys(params).length === 1) { setError('변경한 내용이 없어요.'); return; }
    setError(null);
    setId(c.request('wine.save', params));
  }
  return <Modal title={initial ? '와인 기록 수정' : '와인 등록'} wide onClose={onClose}><form onSubmit={submit}>
    {step === 0 && <>
    <label className="field"><span>와인 이름</span><input autoComplete="off" aria-label="와인 이름" maxLength={200} placeholder="와인 이름" required value={form.name} disabled={c.busy} onChange={e => change('name', e.target.value)} /></label>
    <div className="form-grid"><Select label="와인 종류" value={form.kind} disabled={c.busy} onChange={v => change('kind', v)}>{Object.entries(KIND).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select><Select label="보관 위치" value={form.position} disabled={c.busy} onChange={v => change('position', v)}>{Object.entries(POSITION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></div>
    <div className="form-grid"><label className="field"><span>보관 시작일</span><input type="date" aria-label="보관 시작일" required value={form.saved_date} disabled={c.busy} onChange={e => change('saved_date', e.target.value)} /></label><label className="field"><span>수량</span><input type="number" aria-label="와인 수량" min="1" step="1" required value={form.count} disabled={c.busy} onChange={e => change('count', Number(e.target.value))} /></label></div>
    </>}
    {step === 1 && <>
    <div className="rating-field"><span>나의 평점</span><div role="group" aria-label="나의 평점">{[1, 2, 3, 4, 5].map(n => <button type="button" key={n} aria-label={`${n}점`} aria-pressed={form.rating === n} disabled={c.busy} className={n <= form.rating ? 'selected' : ''} onClick={() => change('rating', form.rating === n ? 0 : n)}><Star size={27} fill={n <= form.rating ? 'currentColor' : 'none'} /></button>)}<small>{form.rating ? `${form.rating} / 5` : '아직 평가 전'}</small></div></div>
    <label className="field"><span>테이스팅 메모</span><textarea aria-label="테이스팅 메모" maxLength={10000} rows={3} placeholder="향, 맛 등 기록" value={form.notes} disabled={c.busy} onChange={e => change('notes', e.target.value)} /></label>
    <div className="form-toggles"><Toggle label="개봉한 와인" checked={form.opened} disabled={c.busy} onChange={v => change('opened', v)} /><Toggle label="보관 종료" checked={form.empty} disabled={c.busy} onChange={v => change('empty', v)} /></div>
    </>}
    <InlineError message={error || c.error || (['failed', 'uncertain'].includes(result?.status || '') ? result?.error?.message || null : null)} />
    <div className="modal-actions">{step === 1 && <Button onClick={() => setStep(0)} disabled={c.busy}>이전</Button>}<Button onClick={onClose} disabled={c.busy}>{result?.status === 'uncertain' ? '닫고 목록 확인' : '취소'}</Button><Button type="submit" variant="primary" disabled={c.locked || result?.status === 'uncertain'}>{c.busy ? '와인 저장 중' : '와인 저장'}</Button>{step === 0 && <Button disabled={c.busy} onClick={() => { if (!form.name.trim() || !Number.isInteger(form.count) || form.count < 1) { setError('와인 이름과 1병 이상의 수량을 입력해 주세요.'); return; } setError(null); setStep(1); }}>상세 입력</Button>}</div>
  </form></Modal>;
}
