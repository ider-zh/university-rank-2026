import { UsersRound } from 'lucide-react';
import type { Language } from '../lib/gaokao-copy';

const labels = {
  zh: ['校友与人物','展开查看','收起','重新加载'],
  en: ['Alumni & people','Explore','Collapse','Try again'],
  ja: ['卒業生と人物','開く','閉じる','再読み込み'],
};

export default function AlumniBody({ locale }: { locale: Language }) {
  const [title,open,close,retry] = labels[locale];
  const label = <span data-alumni-title={title}>
    <UsersRound className="school-icon" aria-hidden="true" />{title}
    <span data-total className="ml-2 text-sm font-normal tabular-nums text-muted" />
  </span>;
  return <>
    <summary className="hidden items-center justify-between gap-4 py-2 text-lg font-semibold md:flex">
      {label}
      <span className="text-sm font-normal text-muted">
        <span className="group-open:hidden">{open} ↓</span>
        <span className="hidden group-open:inline">{close} ↑</span>
      </span>
    </summary>
    <h2 className="py-2 text-lg font-semibold md:hidden">{label}</h2>
    <div data-status role="status" aria-live="polite" className="py-6 text-sm text-muted empty:hidden" />
    <button data-retry type="button" hidden className="mb-6 rounded border border-line px-4 py-2 text-sm">{retry}</button>
    <div id="alumni-grid" data-people className="alumni-grid mt-4" />
    <button data-more-people className="school-more" type="button" hidden aria-controls="alumni-grid" />
  </>;
}
