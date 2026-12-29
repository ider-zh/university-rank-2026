"""Small, version-pinned adapters for the independently packaged readers on 227.

The exact deployed sources are inputs. Never replace those packages with a
different checkout. The caller must stage, test, and back up the output first.
"""
from .roster_client import require, digest

SCAN = "1b539094ead17033acd9a2ecdc7c2678be1e721fc5c06a66feda1fd15f95f91e"
STORE = "98c589118ce97cc29912c30c2eaf15cd86574b2d7b090632d7157298171ffc5d"
NEWS = ("[Service]\n"
        "Environment=NEWS_ROSTER=%h/.local/share/unirank/rosters/current/inputs/published.json\n")

SCAN_HELPER = '''
def _approved_refresh(items, ranking, batch):
    # The global worker owns coverage. Only revisit approved, still active
    # QIDs in this legacy batch. Never replace its evidence or input epoch.
    live = Path.home() / ".local/share/unirank/wiki-extract/thousand-a0e30d/live"
    if Path(batch).resolve() != live.resolve():
        return items
    from .roster_client import eligible_refresh
    return eligible_refresh(items, ranking)


'''

RESEARCH_HELPER = '''
def catalog(path=CATALOG):
    # The old admissions catalog only contributes aliases at build time.
    # An explicit operator selection may narrow eligibility, never expand it.
    from .roster_client import research_catalog
    active = research_catalog()
    if Path(path) == CATALOG:
        return active
    requested = _subset_catalog(Path(path))
    if not requested or not requested.keys() <= active.keys():
        raise Fault("invalid-roster")
    if any(not aliases <= active[q] for q, aliases in requested.items()):
        raise Fault("unverified-alias")
    return requested


def _subset_catalog(path):
'''


def adapt(path, original, old, substitutions):
    require(digest(original) == old, "changed installation " + path)
    text = original.decode("utf8")
    for before, after in substitutions:
        require(text.count(before) == 1, "unexpected installation " + path)
        text = text.replace(before, after)
    compile(text, path, "exec")
    return text.encode("utf8")


def scan_reader(original):
    line = "    items = import_ranking(ranking, duplicates=duplicate_qids)\n"
    entry = "def cmd_scan(args) -> int:\n"
    return adapt("production.py", original, SCAN, [
        (entry, SCAN_HELPER.lstrip("\n") + entry),
        (line, line + "    items = _approved_refresh(items, ranking, args.batch)\n"),
    ])


def research_reader(original):
    return adapt("store.py", original, STORE, [
        ("\ndef catalog(path=CATALOG):\n", RESEARCH_HELPER),
    ])
