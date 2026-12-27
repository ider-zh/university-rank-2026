import { ArrowLeft, ArrowRight, ArrowUpRight, BookOpen, LibraryBig } from 'lucide-react';
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { courseCards, schoolExtras } from '../lib/school-extras.mjs';
import type { Language } from '../lib/gaokao-copy';

const names = { icourse163: '中国大学MOOC', chinaooc: 'ChinaOOC', youtube: 'YouTube', coursera: 'Coursera', edx: 'edX', mit_ocw: 'MIT OpenCourseWare' };
const labels = {
  zh: ['在线课程', '上一门课程', '下一门课程', '在新标签页打开'],
  en: ['Online courses', 'Previous course', 'Next course', 'Opens in a new tab'],
  ja: ['オンライン講座', '前の講座', '次の講座', '新しいタブで開く'],
};
type Card = { id: string; title: string; platform: keyof typeof names; url: string; image: string };
type Props = { id: string; locale: Language };

function Cover({ image }: { image: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="course-cover" aria-hidden="true">
      {image && !failed
        ? <img src={image} loading="lazy" decoding="async" alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)} />
        : <BookOpen size={40} strokeWidth={1.35} />}
    </span>
  );
}

function Shelf({ id, locale }: Props) {
  const [cards, setCards] = useState<Card[]>([]);
  const [edges, setEdges] = useState({ first: true, last: true });
  const list = useRef<HTMLUListElement>(null);
  const [heading, prev, next, external] = labels[locale];
  useEffect(() => {
    let active = true;
    schoolExtras(id).then(data => {
      if (active) setCards(courseCards(data.courses, id, locale));
    });
    return () => { active = false; };
  }, [id, locale]);

  useEffect(() => {
    const rail = list.current;
    if (!rail) return;
    const update = () => {
      const first = rail.scrollLeft <= 1;
      const last = rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 1;
      setEdges(old => old.first === first && old.last === last ? old : { first, last });
    };
    update();
    rail.addEventListener('scroll', update, { passive: true });
    const observer = new ResizeObserver(update);
    observer.observe(rail);
    return () => { observer.disconnect(); rail.removeEventListener('scroll', update); };
  }, [cards]);

  if (!cards.length) return null;
  function move(step: number) {
    const rail = list.current!;
    const stride = rail.children[1] as HTMLElement;
    rail.scrollBy({ left: step * stride.offsetLeft, behavior: 'instant' });
  }
  function navigate(event: KeyboardEvent<HTMLAnchorElement>, index: number) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const target = event.key === 'Home' ? 0 : event.key === 'End' ? cards.length - 1
      : event.key === 'ArrowLeft' ? index - 1 : event.key === 'ArrowRight' ? index + 1 : null;
    if (target === null) return;
    event.preventDefault();
    const card = list.current!.children[target]?.querySelector('a');
    if (!card) return;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
  }
  return (
    <section id="courses" aria-labelledby="course-title" data-school-section={heading} className="border-t border-line py-9">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 id="course-title" className="text-lg font-semibold">
          <LibraryBig className="school-icon" aria-hidden="true" />{heading}
        </h2>
        {cards.length > 1 && !(edges.first && edges.last) && <div className="course-controls">
          <button type="button" aria-controls="course-list" aria-label={prev} aria-disabled={edges.first}
            onClick={() => !edges.first && move(-1)}><ArrowLeft size={18} aria-hidden="true" /></button>
          <button type="button" aria-controls="course-list" aria-label={next} aria-disabled={edges.last}
            onClick={() => !edges.last && move(1)}><ArrowRight size={18} aria-hidden="true" /></button>
        </div>}
      </div>
      <ul id="course-list" ref={list} className="course-list">
        {cards.map((card, index) => (
          <li key={card.id}>
            <a href={card.url} rel="noopener noreferrer" target="_blank" onKeyDown={event => navigate(event, index)}>
              <Cover image={card.image} />
              <span className="course-platform">{names[card.platform]}<ArrowUpRight size={18} aria-hidden="true" /></span>
              <span className="course-title">{card.title}</span>
              <span className="sr-only">{external}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function SchoolCourses(props: Props) {
  return <Shelf key={props.id + '/' + props.locale} {...props} />;
}
