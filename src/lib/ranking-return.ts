// Navigation is optional, including on older mobile browsers.
declare global {
  interface Window {
    navigation?: {
      currentEntry: NavigationHistoryEntry | null;
      entries(): NavigationHistoryEntry[];
      updateCurrentEntry(options: { state: unknown }): void;
    };
  }
}

function navigationApi() {
  return window.navigation;
}

// Referrer policies can hide even same-origin history URLs. Mark the source
// entry with the public school's route, without copying any filters to it.
export function markRankingVisit(link: URL | HTMLAnchorElement) {
  const nav = navigationApi();
  if (!nav?.currentEntry || link.origin !== location.origin) return;
  const previous = nav.currentEntry.getState();
  nav.updateCurrentEntry({
    state: { ...(typeof previous === "object" ? previous : {}), rankingTarget: link.pathname + link.search },
  });
}
