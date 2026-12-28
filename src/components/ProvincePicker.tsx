import { Check, ChevronDown } from 'lucide-react';
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { Province } from '../lib/gaokao-data';

type Props = {
  choices: Province[];
  province?: Province;
  onChange: (id: string) => void;
};

// The native selector remains in use for shorter lists.
export default function ProvincePicker({ choices, province, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const grid = useRef<HTMLDivElement>(null);
  const matches = choices.filter(p => p.name.includes(search.trim()));

  useEffect(() => {
    if (!open) return;
    input.current?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [open]);

  function close(id?: string) {
    setOpen(false);
    trigger.current?.focus();
    if (id !== undefined) onChange(id);
  }
  function navigate(e: KeyboardEvent<HTMLDivElement>) {
    if (!open || e.nativeEvent.isComposing) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
      return;
    }
    if (!matches.length || !grid.current) return;
    const items = [...grid.current.querySelectorAll('button')];
    if (e.target === input.current) {
      if (e.key === 'ArrowDown') items[0]?.focus();
      else if (e.key === 'Enter') close(String(matches[0].id));
      else return;
      e.preventDefault();
      return;
    }
    const index = items.indexOf(e.target as HTMLButtonElement);
    if (index < 0) return;
    const columns = getComputedStyle(grid.current).gridTemplateColumns.split(' ').length;
    const next: Record<string, number> = {
      ArrowLeft: index - 1, ArrowRight: index + 1, ArrowUp: index - columns,
      ArrowDown: index + columns, Home: 0, End: items.length - 1,
    };
    if (!Object.hasOwn(next, e.key)) return;
    e.preventDefault();
    if (next[e.key] < 0) input.current?.focus();
    else items[Math.min(next[e.key], items.length - 1)]?.focus();
  }

  return <div className="g-picker" ref={root} onKeyDown={navigate}
    onBlur={event => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
    }}>
    <div className="g-picker-control">
      <span id="province-label">招生省</span>
      <button ref={trigger} type="button" name="province" value={province?.id ?? ''}
        aria-labelledby="province-label province-value" aria-expanded={open} aria-controls="province-panel"
        onClick={() => { setSearch(''); setOpen(!open); }}>
        <span id="province-value">{province?.name ?? '选择招生省'}</span>
        <ChevronDown size={16} aria-hidden />
      </button>
    </div>
    <div id="province-panel" className="g-picker-panel" hidden={!open} role="group" aria-label="选择招生省">
      <div className="g-picker-search">
        <input type="search" ref={input} aria-label="搜索招生省" placeholder="搜索招生省"
          value={search} onChange={e => setSearch(e.target.value)} />
        {search && <button type="button" onClick={() => { setSearch(''); input.current?.focus(); }}>清空搜索</button>}
        <button type="button" onClick={() => close()}>收起</button>
      </div>
      <div className="g-picker-status">
        <span role="status">{matches.length ? matches.length + ' 个招生省' : '没有匹配的招生省'}{province && ' · 已选' + province.name}</span>
        {province && <button type="button" onClick={() => close('')}>清除选择</button>}
      </div>
      <div className="g-picker-options" ref={grid}>
        {matches.map(p => <button type="button" key={p.id} value={p.id}
          aria-pressed={province?.id === p.id} onClick={() => close(String(p.id))}>
          {province?.id === p.id && <Check size={15} aria-hidden />}{p.name}
        </button>)}
      </div>
    </div>
  </div>;
}
