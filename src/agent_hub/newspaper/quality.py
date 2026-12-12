"""0.19 — only established journals: Purrview presents published work from journals the field relies on.

A paper passes when its journal is one the user listed (Settings › Purrview › Sources), or when the journal is
established by the numbers OpenAlex reports for it: an h-index of at least ``journal_min_h_index`` (100 by default:
the journal has at least 100 papers cited at least 100 times each), or — for a young journal of a known publisher,
which cannot have that yet — a two-year mean citedness (what an impact factor measures) of at least
``journal_min_citedness``. A preprint has no journal and never passes. The numbers are looked up once per journal
(one request for up to 50 journals) and kept for 30 days; when the lookup fails, nothing is filtered and the
edition says so.
"""
from __future__ import annotations

import time

from . import sources

KEEP_DAYS = 30


def issns_of(p: dict) -> list[str]:
    return [str(i).upper() for i in p.get('issn') or [] if i]


def complete(p: dict, client, conf: dict) -> dict:
    """A candidate without its journal (an arXiv entry carrying the journal's DOI): venue and ISSN from Crossref."""
    if issns_of(p) or not p.get('doi'):
        return p
    mail = {'mailto': conf.get('contact_email')} if conf.get('contact_email') else {}
    try:
        found = sources.parse_crossref(client.get_json(sources.CROSSREF + '/works/' + p['doi'], params=mail,
                                                       accept_errors=(404,)) or {})
    except Exception:
        return p
    if not found or not found[0].get('title'):
        return p
    merged = sources.merge(found[0], p)
    for k in ('id', 'score', 'reason', 'slot', 'slot_label', 'helps', 's2_references'):
        if k in p:
            merged[k] = p[k]
    return merged


def journal_stats(issns: list[str], client, conf: dict, store) -> dict:
    """{ISSN: {'name', 'h', 'citedness', 'type'}} for every ISSN that could be looked up (cached in the state)."""
    state = store.state()
    known = dict(state.get('journals') or {})
    now = time.time()
    want = [i for i in dict.fromkeys(issns) if i and (i not in known or now - known[i].get('at', 0) > KEEP_DAYS * 86400)]
    mail = {'mailto': conf.get('contact_email')} if conf.get('contact_email') else {}
    for start in range(0, len(want), 50):
        part = want[start:start + 50]
        data = client.get_json(sources.OPENALEX + '/sources', params=dict(
            mail, filter='issn:' + '|'.join(part), **{'per-page': 50}))
        seen = set()
        for src in (data or {}).get('results') or []:
            stats = src.get('summary_stats') or {}
            row = {'name': src.get('display_name', ''), 'h': int(stats.get('h_index') or 0),
                   'citedness': float(stats.get('2yr_mean_citedness') or 0), 'type': src.get('type') or '',
                   'at': now}
            for issn in list(src.get('issn') or []) + [src.get('issn_l') or '']:
                if issn:
                    known[str(issn).upper()] = row
                    seen.add(str(issn).upper())
        for issn in part:
            if issn not in seen:
                known[issn] = {'name': '', 'h': 0, 'citedness': 0.0, 'type': 'unknown', 'at': now}
    if want:
        store.update_state(journals=known)
    return known


def verdict(p: dict, stats: dict, conf: dict, listed: set[str]) -> tuple[bool, str]:
    """(passes, why not)."""
    issns = issns_of(p)
    if listed and any(i in listed for i in issns):
        return True, ''
    rows = [stats[i] for i in issns if i in stats]
    if not rows:
        return False, 'its journal could not be identified'
    best = max(rows, key=lambda r: (r['h'], r['citedness']))
    if best['type'] in ('repository',):
        return False, 'it is in a repository, not a journal'
    if best['h'] >= int(conf.get('journal_min_h_index', 100)) or \
            best['citedness'] >= float(conf.get('journal_min_citedness', 6.0)):
        return True, ''
    return False, f"{best['name'] or 'its journal'} is not among the established journals (h-index {best['h']})"


def established(papers: list[dict], client, conf: dict, store, log=None, limit: int = 80) -> tuple[list[dict], list[str]]:
    """The leading candidates that are in established journals, in the same order, and notes for the edition."""
    if conf.get('journal_quality', 'established') != 'established':
        return papers, []
    log = log or (lambda *a: None)
    head = [complete(p, client, conf) for p in papers[:limit]]
    listed = set()
    try:
        listed = {i.upper() for i in sources.resolve_journals(conf.get('journals') or [], client, {}, None)}
    except Exception:
        pass
    try:
        stats = journal_stats([i for p in head for i in issns_of(p)], client, conf, store)
    except Exception as exc:
        log('source-error', 'journal quality', str(exc)[:200])
        return papers, ['The journals could not be checked today (OpenAlex did not answer): no paper was left out '
                        'for its journal.']
    kept, out = [], 0
    for p in head:
        ok, why = verdict(p, stats, conf, listed)
        if ok:
            kept.append(p)
        else:
            out += 1
            log('journal-left-out', p.get('title', '')[:80], why)
    notes = [f'{out} paper(s) left out: not from an established journal.'] if out else []
    return kept, notes
