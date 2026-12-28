import ProvincePicker from './ProvincePicker';
import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, GraduationCap, Search } from 'lucide-react';
import { labels, provinceNames, type Language } from '../lib/gaokao-copy';
import {
  loadProvince,
  schoolCatalog,
  years,
  type Line,
  type Data,
  type Province,
  type Catalog,
  type Year,
} from '../lib/gaokao-data';
import { displayedNumber, displayText, findGroupInstitution, groupName } from '../lib/gaokao.mjs';
import { profilePath, type School } from '../lib/gaokao-schools';
import {
  fetchGeoProvince,
  gaokaoAllowed,
  readRememberedProvince,
  rememberProvince,
  resolveProvinceId,
  validProvinceChoice,
} from '../lib/gaokao-gate.mjs';
import { browserProfileApiBase } from '../lib/runtime-config.mjs';
import campusCodes from '../data/gaokao-campus-codes.json';
import '../styles/gaokao.css';

type Props = {
  locale: Language;
  school: School;
  countryCode?: string;
  profileApiBase?: string;
};
type Change = (values: Record<string, string>, replace?: boolean) => void;
type View = { locale: Language; province: Province; query: URLSearchParams; change: Change; year: Year };
const format = (n: number) => n.toLocaleString('en-US');
const name = (p: Province, locale: Language) => (locale === 'en' ? provinceNames[p.id] : p.name);
const reset = { page: '', majorPage: '', selected: '' };
const clear = { ...reset, subject: '', batch: '', q: '' };

export default function Gaokao(props: Props) {
  // Return before SchoolLines so blocked locales/countries never fire the
  // admissions catalog or province score requests.
  if (!gaokaoAllowed({ locale: props.locale, countryCode: props.countryCode, mapped: true })) return null;
  return <SchoolLines key={props.school.school_id} {...props} />;
}

function SchoolLines({ locale, school, profileApiBase }: Props) {
  const resolvedProfileApiBase = profileApiBase ?? browserProfileApiBase();
  const code = String(school.school_id);
  const t = labels(locale);
  const [query, setQuery] = useState<URLSearchParams | null>(null);
  const [catalog, setCatalog] = useState<Catalog>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const notes = campusCodes.filter((c) => c.school_id === school.school_id);
  useEffect(() => {
    const read = () => {
      const url = new URL(location.href);
      if (school.qid && url.searchParams.has('school')) {
        url.searchParams.delete('school');
        history.replaceState(history.state, '', url);
      }
      setQuery(url.searchParams);
    };
    read();
    window.addEventListener('popstate', read);
    if (['#gaokao', '#majors', '#institutions'].includes(location.hash))
      document.getElementById('gaokao')?.scrollIntoView({ behavior: 'instant' });
    return () => window.removeEventListener('popstate', read);
  }, [school.qid]);
  useEffect(() => {
    if (!query) return;
    window.dispatchEvent(new Event('unirank:locationchange'));
  }, [query]);
  useEffect(() => {
    let active = true;
    schoolCatalog(code)
      .then((value) => {
        if (active) setCatalog(value);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
    };
  }, [code, attempt]);

  const change: Change = (values, replace) => {
    const url = new URL(location.href);
    for (const [k, v] of Object.entries(values)) {
      // A manual reset must survive reload. A year change re-resolves defaults.
      if (v || (k === 'province' && !values.year)) url.searchParams.set(k, v);
      else url.searchParams.delete(k);
    }
    // With storage disabled the current URL still remembers a manual choice.
    if (values.year && !readRememberedProvince()) {
      const keep = validProvinceChoice(query?.get('province'), catalog?.[values.year as Year]);
      if (keep) url.searchParams.set('province', keep);
    }
    url.hash = 'gaokao';
    history[replace ? 'replaceState' : 'pushState'](history.state, '', url);
    setQuery(url.searchParams);
  };
  const available = years.filter((y) => catalog?.[y].length);
  const year = available.find((y) => y === query?.get('year')) ?? available[0];
  const choices = catalog?.[year] ?? [];
  const province = choices.find((p) => String(p.id) === query?.get('province'));
  const geoTried = useRef(false);
  const seedProvince = (id: string) => {
    const url = new URL(location.href);
    url.searchParams.set('province', id);
    // Initial resolution must not add #gaokao or scroll the page.
    history.replaceState(history.state, '', url);
    setQuery(new URLSearchParams(url.searchParams));
  };
  useEffect(() => {
    if (!query || !catalog || !year) return;
    const urlValue = query.get('province');
    const resolution = resolveProvinceId({
      urlPresent: urlValue !== null,
      urlId: urlValue ?? '',
      storedId: readRememberedProvince(),
      choices,
    });
    // A deep link, history traversal or geo result is only a page choice.
    // Only an explicit user selection (including clear) writes the preference.
    if (resolution.source === 'url') return;
    if (resolution.id) {
      seedProvince(resolution.id);
      return;
    }
    if (urlValue === '' || geoTried.current) return;
    geoTried.current = true;
    let active = true;
    fetchGeoProvince(resolvedProfileApiBase).then((geoId) => {
      if (!active || !geoId) return;
      const id = validProvinceChoice(geoId, choices);
      if (id) seedProvince(id);
    });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, catalog, year]);
  return (
    <section id="gaokao" data-school-section={!failed && available.length ? t.title : undefined} className="gaokao" aria-labelledby="g-heading" lang={locale}>
      <div className="g-top">
        <div>
          <h2 id="g-heading" className="display">
            <GraduationCap className="school-icon" aria-hidden="true" />{t.title}
          </h2>
          <small lang="zh">{school.title}</small>
        </div>
      </div>
      {!!notes.length && (
        <div className="g-campus">
          {notes.map((c) => (
            <p key={c.campus_id}>
              <a href={profilePath(locale, String(c.campus_id))} className="underline underline-offset-4">
                {c.note[locale]} ↗
              </a>
            </p>
          ))}
        </div>
      )}
      {failed ? (
        <Retry
          locale={locale}
          onClick={() => {
            setFailed(false);
            retry((n) => n + 1);
          }}
        />
      ) : !catalog || !query ? (
        <p role="status">{t.loading}</p>
      ) : (
        <ProvinceView
          {...{ locale, school, province, query, change, year, choices, available }}
        />
      )}
    </section>
  );
}

function Retry({ locale, onClick }: { locale: Language; onClick: () => void }) {
  const t = labels(locale);
  return (
    <div className="g-message" role="alert">
      {t.error}
      <button className="ml-4 underline" onClick={onClick}>
        {t.retry}
      </button>
    </div>
  );
}

function ProvinceView({
  locale,
  school,
  province,
  query,
  change,
  year,
  choices,
  available,
}: Props & Omit<View, 'province'> & { province?: Province; choices: Province[]; available: Year[] }) {
  const t = labels(locale);
  // Keep the filters mounted for keyboard focus. Each Province belongs to
  // one annual catalog; old responses are never rendered for a new choice.
  const [result, setResult] = useState<{ province: Province; year: Year; data?: Data }>();
  const current = result && result.province === province && result.year === year ? result : undefined;
  const data = current?.data;
  const failed = current && !data;
  function choose(id: string) {
    rememberProvince(id);
    change({ ...clear, province: id });
  }
  const [attempt, retry] = useState(0);
  useEffect(() => {
    setResult(undefined);
    if (!province) return;
    const controller = new AbortController();
    loadProvince(year, province, String(school.school_id), school.title, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setResult({ province, year, data: result });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ province, year });
      });
    return () => controller.abort();
  }, [province, school.school_id, school.title, attempt, year]);

  const options = useMemo(() => {
    const all = [...(data?.institutions || []), ...(data?.majors || [])];
    const values = (key: 'batch_name' | 'subject_category') => [
      ...new Set(all.map((row) => row[key]).filter(displayText)),
    ];
    return { subject: values('subject_category'), batch: values('batch_name') };
  }, [data]);
  return (
    <>
      <div className="g-filters">
        <label>
          {t.year}
          <select
            name="year"
            value={year}
            onChange={(e) => change({ ...clear, year: e.target.value, province: '' })}
          >
            {available.map((y) => (
              <option key={y}>{y}</option>
            ))}
          </select>
        </label>
        {choices.length > 10 ? (
          <ProvincePicker key={year} choices={choices} province={province} onChange={choose} />
        ) : (
          <label>
            {t.province}
            <select name="province" value={province?.id ?? ''} onChange={e => choose(e.target.value)}>
              <option value="">{t.choose}</option>
              {choices.map(p => <option key={p.id} value={p.id}>{name(p, locale)}</option>)}
            </select>
          </label>
        )}
        {(['subject', 'batch'] as const).map((k) => (
          <label key={k}>
            {t[k]}
            <select
              name={k}
              disabled={!options[k].length}
              value={query.get(k) || ''}
              onChange={(e) => change({ ...reset, [k]: e.target.value })}
            >
              <option value="">{t.all}</option>
              {options[k].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
        ))}
        <button onClick={() => change(clear)}>{t.reset}</button>
      </div>
      {province &&
        (failed ? (
          <Retry
            locale={locale}
            onClick={() => {
              setResult(undefined);
              retry((n) => n + 1);
            }}
          />
        ) : !data ? (
          <p className="g-message" role="status">
            {t.loading}
          </p>
        ) : (
          [false, true].map(
            (major) =>
              (major ? data.majors : data.institutions).length > 0 && (
                <Results key={String(major)} {...{ locale, query, change, province, data, major, year }} />
              )
          )
        ))}
    </>
  );
}

function Results({ locale, query, change, province, data, major, year }: View & { data: Data; major: boolean }) {
  const t = labels(locale);
  const title = major ? t.search : t.lines;
  const anchor = major ? 'majors' : 'institutions';
  const pageKey = major ? 'majorPage' : 'page';
  const text = major ? query.get('q') || '' : '';
  const keyword = text.trim().toLowerCase();
  const subject = query.get('subject'),
    batch = query.get('batch');
  const source = major ? data.majors : data.institutions;
  const rows = useMemo(
    () =>
      source.filter(
        (r) =>
          (!subject || r.subject_category === subject) &&
          (!batch || r.batch_name === batch) &&
          (!keyword ||
            [r.major_name, r.category, r.discipline, r.major_code].some((v) =>
              displayText(v)?.toLowerCase().includes(keyword)
            ))
      ),
    [source, subject, batch, keyword]
  );
  const size = 10;
  const pages = Math.ceil(rows.length / size);
  const page = Math.min(pages, Math.max(1, Math.floor(Number(query.get(pageKey))) || 1));
  function go(n: number) {
    change({ [pageKey]: String(n), ...(major ? { selected: '' } : {}) });
    document.getElementById(anchor)?.scrollIntoView();
  }
  const hidden = '—';
  const value = (v?: string) => displayText(v) || hidden;
  const number = (row: Line, key: 'score_min' | 'rank_min') => {
    const n = displayedNumber(row[key], row[key === 'score_min' ? 'score_min_status' : 'rank_min_status']);
    return n === null ? hidden : format(n);
  };
  const heading = major ? t.major : t.school;
  const search = t.findMajor;
  return (
    <section className="g-results" id={anchor}>
      <div className="g-section">
        <h3>
          {title}{' '}
          <small aria-live="polite">
            {format(rows.length)} {locale === 'en' && rows.length === 1 ? 'record' : t.records}
          </small>
        </h3>
        {major && (
          <label className="g-search">
            <span className="sr-only">{search}</span>
            <Search size={17} aria-hidden />
            <input
              type="search"
              value={text}
              placeholder={search}
              onChange={(e) => change({ q: e.target.value, [pageKey]: '', selected: '' }, true)}
            />
          </label>
        )}
      </div>
      {!rows.length ? (
        <p className="g-message">{t.noMatches}</p>
      ) : (
        <table className={pages > 1 ? "g-table g-table--paged" : "g-table"}>
          <caption className="sr-only">
            {name(province, locale)} {year} {title}
          </caption>
          <thead>
            <tr>
              <th scope="col">{heading}</th>
              <th scope="col" className="g-secondary">
                {t.subject} / {t.batch}
              </th>
              <th scope="col" className="g-secondary">
                {t.group} / {t.requirement}
              </th>
              <th scope="col" className="g-number">
                {t.score} ↓
              </th>
              <th scope="col" className="g-number">
                {t.rank}
              </th>
            </tr>
          </thead>
          {rows.slice((page - 1) * size, page * size).map((r) => {
            const id = r.school_id + '-' + r.source_line;
            const linked =
              major &&
              Boolean(r.group_line) &&
              findGroupInstitution(r, data.institutions);
            const details = linked || displayText(r.major_subject);
            const expanded = Boolean(major && details && query.get('selected') === id);
            const track = (
              <>
                {value(r.subject_category)} · {value(r.batch_name)}
                {displayText(r.admission_type) && (
                  <small>
                    {t.type} {r.admission_type}
                  </small>
                )}
              </>
            );
            const group = (
              <>
                {groupName(r) || hidden}
                {displayText(r.group_subject) && <small>{r.group_subject}</small>}
              </>
            );
            return (
              <tbody key={id}>
                <tr className="g-row">
                  <th scope="row">
                    {major &&
                      (details ? (
                        <button aria-expanded={expanded} onClick={() => change({ selected: expanded ? '' : id })}>
                          {value(r.major_name)} <ChevronDown size={15} aria-hidden />
                        </button>
                      ) : (
                        value(r.major_name)
                      ))}
                    {!major && r.school}
                    {major && (
                      <small>
                        {[
                          displayText(r.major_code) && t.code + ' ' + r.major_code,
                          displayText(r.category) && t.category + ' ' + r.category,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </small>
                    )}
                  </th>
                  <td className="g-secondary">{track}</td>
                  <td className="g-secondary">{group}</td>
                  <td className="g-score">{number(r, 'score_min')}</td>
                  <td>{number(r, 'rank_min')}</td>
                </tr>
                <tr className="g-mobile">
                  <td colSpan={5}>
                    {track} · {t.group} {group}
                  </td>
                </tr>
                {expanded && (
                  <tr className="g-detail">
                    <td colSpan={5}>
                      {displayText(r.major_subject) && (
                        <p>
                          {t.major} · {t.requirement}　{r.major_subject}
                        </p>
                      )}
                      {linked && (
                        <p>
                          {t.groupLine}　{groupName(linked)} · {t.score} {number(linked, 'score_min')} · {t.rank}{' '}
                          {number(linked, 'rank_min')}
                        </p>
                      )}
                    </td>
                  </tr>
                )}
              </tbody>
            );
          })}
        </table>
      )}
      {pages > 1 && (
        <nav className="g-pages" aria-label={title}>
          <button disabled={page === 1} onClick={() => go(page - 1)}>
            {t.previous}
          </button>
          <label>
            <span className="sr-only">{t.page}</span>
            <input
              type="number"
              min="1"
              max={pages}
              defaultValue={page}
              key={page}
              onKeyDown={(e) => {
                if (e.key === 'Enter') e.currentTarget.blur();
              }}
              onBlur={(e) => {
                if (e.target.value && e.target.validity.valid) go(Number(e.target.value));
                else e.target.value = String(page);
              }}
            />
            / {format(pages)}
          </label>
          <button disabled={page === pages} onClick={() => go(page + 1)}>
            {t.next}
          </button>
        </nav>
      )}
    </section>
  );
}
