import { useSharedState } from './shared-ui';
import { ChevronLeft, ChevronRight } from 'lucide-react';

// A mirrored page must contain the same records on both display sizes.
export function usePageSize(wide: number, narrow: number, _media?: string) {
  return Math.min(wide, narrow);
}

export function usePage<T>(items: T[], size: number, key: string) {
  const [requested, setRequested] = useSharedState(key, 0);
  const pages = Math.max(1, Math.ceil(items.length / size));
  const page = Math.min(requested, pages - 1);
  return { page, pages, offset: page * size, items: items.slice(page * size, (page + 1) * size), setPage: setRequested };
}
export function PageControls({ page, pages, setPage, label }: { page: number; pages: number; setPage: (page: number) => void; label: string }) {
  if (pages <= 1) return null;
  return <nav className="page-controls" aria-label={`${label} 페이지`}>
    <button type="button" className="icon-button" aria-label={`${label} 이전 페이지`} disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={20} /></button>
    <span aria-live="polite">{page + 1} / {pages}</span>
    <button type="button" className="icon-button" aria-label={`${label} 다음 페이지`} disabled={page === pages - 1} onClick={() => setPage(page + 1)}><ChevronRight size={20} /></button>
  </nav>;
}
