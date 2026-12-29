import { ui } from '../lib/i18n.mjs';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { endpoint, getJSON, prefix, validateSite, type Site } from '../lib/site';
import type { Language } from '../lib/gaokao-copy';

const Snapshot = createContext<Site | null>(null);
export function useSite() {
  const site = useContext(Snapshot);
  if (!site) throw Error('Missing site');
  return site;
}

export function Retry({ locale, retry }: { locale: Language; retry: () => void }) {
  return <div role="alert" className="py-6">
    <button className="rounded border border-line px-4 py-2 underline" onClick={() => {
      window.dispatchEvent(new Event('unirank:retry'));
      retry();
    }}>
      {ui(locale,'retry')}
    </button>
  </div>;
}

export function Loading({ locale }: { locale: Language }) {
  return <p role="status" className="py-8">{ui(locale,'loading')}</p>;
}

// Keep a single snapshot for a whole page, including lazy sections. Only a
// conflicting read may bypass the normal interval, once per refresh cycle.
export default function SiteProvider({ locale, children, intro }: { locale: Language; children: ReactNode; intro?:ReactNode }) {
  const [site, setSite] = useState<Site>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let current = site;
    let timer: number | undefined;
    let pending = false;
    let lastCheck = 0;
    let recovered = false;
    let failures = 0;
    function schedule() {
      clearTimeout(timer);
      if (!document.hidden && !controller.signal.aborted && failures < 4) {
        timer = window.setTimeout(() => check(), 60000 * 2 ** failures);
      }
    }
    async function check(conflict = false) {
      if (pending || document.hidden || controller.signal.aborted) return;
      pending = true;
      lastCheck = Date.now();
      if (!conflict) recovered = false;
      try {
        let next:Site;
        try {
          next = validateSite(await getJSON<Site>(endpoint, controller.signal));
        } catch (error) {
          if (conflict || !(error instanceof Error) || error.message !== '409') throw error;
          recovered = true;
          next = validateSite(await getJSON<Site>(endpoint, controller.signal));
        }
        if (conflict && current?.version === next.version) throw Error('Expired snapshot');
        if (current?.version !== next.version) {
          current = next;
          setSite(next);
        } else {
          window.dispatchEvent(new Event('unirank:refresh'));
        }
        failures = 0;
        setFailed(false);
      } catch (error) {
        if (controller.signal.aborted) return;
        failures++;
        if (conflict || (error instanceof Error && ['404','410','503'].includes(error.message))) {
          current = undefined;
          setSite(undefined);
        }
        setFailed(true);
      } finally {
        pending = false;
        schedule();
      }
    }
    function expired(event: Event) {
      if (!current || !(event instanceof CustomEvent) || typeof event.detail !== 'string' ||
          !event.detail.startsWith(prefix(current))) return;
      if (pending) return;
      if (recovered) {
        current = undefined;
        setSite(undefined);
        setFailed(true);
        return;
      }
      recovered = true;
      void check(true);
    }
    function resume(event: Event) {
      clearTimeout(timer);
      if (document.hidden) return;
      if (event.type === "visibilitychange" || Date.now() - lastCheck > 3000 || (event instanceof PageTransitionEvent && event.persisted)) void check();
      else schedule();
    }
    window.addEventListener('unirank:retry', () => { recovered = false; }, {signal:controller.signal});
    void check();
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('pageshow', resume);
    window.addEventListener('unirank:expired', expired);
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', resume);
      window.removeEventListener('pageshow', resume);
      window.removeEventListener('unirank:expired', expired);
    };
  }, [attempt]);
  return <>
    {!site && intro}
    {failed && <Retry locale={locale} retry={() => { setFailed(false); retry(n => n + 1); }} />}
    {site ? <Snapshot.Provider value={site}>{children}</Snapshot.Provider> : !failed && <Loading locale={locale} />}
  </>;
}
