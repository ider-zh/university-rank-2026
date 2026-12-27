import { useId, useRef, type KeyboardEvent, type MouseEvent } from "react";
import {
  Atom,
  Binary,
  BookOpenText,
  Boxes,
  Brain,
  BriefcaseBusiness,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
  Cog,
  Dna,
  DraftingCompass,
  Earth,
  FlaskConical,
  GraduationCap,
  Landmark,
  LayoutGrid,
  Leaf,
  Mountain,
  Palette,
  Radical,
  ScrollText,
  Stethoscope,
  UsersRound,
  X,
  type LucideIcon,
} from "lucide-react";
import { subjectNames, type Subject, type Locale } from "../lib/catalog-types";

type Language = Locale | "ja";
type Props = {
  locale: Language;
  subjects: Subject[];
  selected: string;
  ready: boolean;
  onSelect: (id: string) => void;
};

// The manifest determines which subjects exist and where their results live.
const subjectsByName: Record<string, [LucideIcon, string]> = {
  Art: [Palette, "芸術"],
  Biology: [Dna, "生物学"],
  Business: [BriefcaseBusiness, "経営学"],
  Chemistry: [FlaskConical, "化学"],
  "Computer science": [Binary, "計算機科学"],
  Economics: [ChartNoAxesCombined, "経済学"],
  Engineering: [Cog, "工学"],
  "Engineering disciplines": [DraftingCompass, "工学系分野"],
  "Environmental science": [Leaf, "環境科学"],
  Geography: [Earth, "地理学"],
  Geology: [Mountain, "地質学"],
  History: [ScrollText, "歴史学"],
  "Materials science": [Boxes, "材料科学"],
  Mathematics: [Radical, "数学"],
  Medicine: [Stethoscope, "医学"],
  Philosophy: [BookOpenText, "哲学"],
  Physics: [Atom, "物理学"],
  "Political science": [Landmark, "政治学"],
  Psychology: [Brain, "心理学"],
  Sociology: [UsersRound, "社会学"],
};

const copy = {
  zh: { label: "学科", title: "选择榜单", overall: "综合排名", close: "关闭" },
  en: { label: "Subject", title: "Choose a ranking", overall: "Overall ranking", close: "Close" },
  ja: { label: "分野", title: "ランキングを選択", overall: "総合ランキング", close: "閉じる" },
};

function subjectLabel(name: string, locale: Language) {
  if (locale === "zh") return subjectNames[name] || name;
  if (locale === "ja") return subjectsByName[name]?.[1] || name;
  return name;
}

export default function SubjectPicker({ locale, subjects, selected, ready, onSelect }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const id = useId();
  const text = copy[locale];
  const current = subjects.find((s) => s.id === selected);
  const Icon = current ? subjectsByName[current.name]?.[0] || GraduationCap : LayoutGrid;

  function open() {
    const panel = dialog.current;
    if (!panel) return;
    panel.showModal();
    const active = panel.querySelector<HTMLElement>('[aria-pressed="true"]');
    active?.focus({ preventScroll: true });
    active?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }

  function close() {
    dialog.current?.close();
  }

  function select(event: MouseEvent<HTMLButtonElement>) {
    const next = event.currentTarget.value;
    close();
    if (next !== selected) onSelect(next);
  }

  function move(event: KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.metaKey || event.ctrlKey) return;
    const list = event.currentTarget;
    const items = Array.from(list.querySelectorAll("button"));
    const index = items.indexOf(event.target as HTMLButtonElement);
    if (index < 0) return;
    const grid = list.querySelector<HTMLElement>(".subject-grid");
    if (!grid) return;
    const columns = getComputedStyle(grid).gridTemplateColumns.split(" ").length;
    const next: Record<string, number> = {
      ArrowUp: Math.max(0, index - columns),
      ArrowDown: index === 0 ? 1 : index + columns,
      ArrowLeft: index - 1,
      ArrowRight: index + 1,
      Home: 0,
      End: items.length - 1,
    };
    if (!(event.key in next)) return;
    event.preventDefault();
    items[next[event.key]]?.focus();
  }

  function dismiss(event: MouseEvent<HTMLDialogElement>) {
    if (event.target === event.currentTarget) close();
  }

  return (
    <div className="subject-picker">
      <span id={id + "-label"}>{text.label}</span>
      <button
        type="button"
        className="ranking-control subject-trigger"
        aria-labelledby={id + "-label " + id + "-choice"}
        aria-haspopup="dialog"
        disabled={!ready}
        onClick={open}
      >
        <Icon size={17} aria-hidden="true" />
        <span id={id + "-choice"}>{current ? subjectLabel(current.name, locale) : text.overall}</span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      <dialog ref={dialog} aria-labelledby={id + "-title"} className="subject-dialog" onClick={dismiss}>
        <div className="subject-sheet">
          <header>
            <h3 className="display" id={id + "-title"}>
              {text.title}
            </h3>
            <button type="button" aria-label={text.close} onClick={close}>
              <X size={20} aria-hidden="true" />
            </button>
          </header>
          <div className="subject-options" onKeyDown={move}>
            <button type="button" value="" aria-pressed={!selected} onClick={select}>
              <LayoutGrid aria-hidden="true" size={20} />
              {text.overall}
              {!selected && <Check aria-hidden="true" size={17} />}
            </button>
            <div className="subject-grid">
              {subjects.map(({ id: key, name }) => {
                const TileIcon = subjectsByName[name]?.[0] || GraduationCap;
                return (
                  <button
                    key={key}
                    type="button"
                    value={key}
                    aria-pressed={selected === key}
                    onClick={select}
                  >
                    <TileIcon aria-hidden="true" size={24} strokeWidth={1.65} />
                    <span>{subjectLabel(name, locale)}</span>
                    {selected === key && <Check size={16} aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </dialog>
    </div>
  );
}
