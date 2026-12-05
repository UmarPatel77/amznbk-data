#!/usr/bin/env python3
"""Counts which books and authors 4chan's /lit/ board is talking about, for amznbk.com/lit4.

Source: 4chan's read-only JSON API (https://github.com/4chan/4chan-API), board /lit/ (https://boards.4chan.org/lit/).
Its rules are kept: at most one request a second, If-Modified-Since on every repeat request, and a thread is fetched
again only when the board says it changed. No post text is kept or published: only how many posts named each book
or author, per hour.

  python3 collect.py STATE_DIR      reads STATE_DIR/state.json (if any), catches up, writes state.json and lit4.json

Each run: the thread list (threads.json); then every thread that changed since the last run; then threads that left
the board since the last run (once more, from the archive, for their last posts); and on the first run, the board's
archive (archive.json: the threads of the last few days), so counting starts with some history.
"""
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

import dictionary

API = 'https://a.4cdn.org'
BOARD = 'lit'
UA = 'amznbk-data/1.0 (+https://github.com/UmarPatel77/amznbk-data)'
GAP = 1.1                  # seconds between requests: the API allows at most one a second
MAX_REQUESTS = 900         # per run, so a run never takes much more than a quarter of an hour
KEEP_HOURS = 32 * 24       # hourly counts kept this long (for the 24-hour, 7-day and 30-day columns)

# ---------------------------------------------------------------------------------------------- fetching
_last = [0.0]
requests_made = [0]


def get(path, since=None):
    """GET API+path as JSON, at most one request a second. Returns (status, last_modified_header, data)."""
    for attempt in range(4):
        wait = _last[0] + GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(API + path, headers={'User-Agent': UA, 'Accept': 'application/json'})
        if since:
            req.add_header('If-Modified-Since', since)
        try:
            requests_made[0] += 1
            with urllib.request.urlopen(req, timeout=30) as r:
                _last[0] = time.time()
                return r.status, r.headers.get('Last-Modified'), json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            _last[0] = time.time()
            if e.code in (304, 404):
                return e.code, None, None
            if e.code < 500 and e.code != 429:
                raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            _last[0] = time.time()
        time.sleep(5 * (attempt + 1))
    raise RuntimeError('4chan API kept failing for ' + path)


def http_date(ts):
    return email.utils.formatdate(ts, usegmt=True)


# ---------------------------------------------------------------------------------------------- matching
def fold(s):
    """Accents off (Bolaño -> Bolano), curly quotes and dashes plain; same length in and out for ASCII text."""
    s = unicodedata.normalize('NFKD', s)
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return (s.replace('’', "'").replace('‘', "'").replace('“', '"').replace('”', '"')
            .replace('–', '-').replace('—', '-'))


QUOTELINK = re.compile(r'<a [^>]*class="quotelink"[^>]*>.*?</a>', re.S)
TAG = re.compile(r'<[^>]+>')
URL = re.compile(r'https?://\S+')


def post_text(p):
    s = (p.get('sub') or '') + '\n' + (p.get('com') or '')
    s = s.replace('<br>', '\n')
    s = QUOTELINK.sub(' ', s)       # >>12345 replies
    s = TAG.sub(' ', s)
    s = html.unescape(s)
    s = URL.sub(' ', s)
    return fold(s)


VERBS = (r'(?:read|reading|reread|rereading|re-read|re-reading|finished|finishing|finish|started|starting|start|'
         r'recommend|recommends|recommended|loved|liked|hated|enjoyed|bought|picked up|halfway through|got through)')


def _alt(aliases):
    return '|'.join(re.escape(fold(a)) for a in sorted(aliases, key=len, reverse=True))


def _bounded(alt, flags=0):
    return re.compile(r'(?<![\w])(?:' + alt + r')(?![\w])', flags)


class Entry:
    def __init__(self, eid, aliases, amb=False):
        self.id = eid
        ci = [a for a in aliases if not a.startswith('=')]
        cs = [a[1:] for a in aliases if a.startswith('=')]
        self.ci = _bounded(_alt(ci), re.I) if ci else None
        self.cs = _bounded(_alt(cs)) if cs else None
        self.amb = amb
        every = ci + cs
        self.ctx = re.compile(r'(?<![\w])' + VERBS + r'\s+(?:the\s+|a\s+)?(?:' + _alt(every) + r')(?![\w])', re.I) if amb else None

    def spans(self, text):
        out = []
        for rx in (self.ci, self.cs):
            if rx:
                out += [m.span() for m in rx.finditer(text)]
        return out


class Matcher:
    def __init__(self):
        self.authors = {a[0]: Entry(a[0], a[2]) for a in dictionary.AUTHORS}
        self.books = []
        for b in dictionary.BOOKS:
            e = Entry(b[0], b[3], len(b) > 4 and b[4])
            e.author = b[2]
            self.books.append(e)

    def match(self, text):
        """(set of book ids, set of author ids) named in one post's text."""
        books, spans = set(), []
        for e in self.books:
            found = e.spans(text)
            if not found:
                continue
            if e.amb and not (e.author and self.authors[e.author].spans(text)) and not e.ctx.search(text):
                continue
            books.add(e.id)
            spans += found
        # an author's name inside a title of someone else's book doesn't count for them ("Kafka on the Shore")
        blank = list(text)
        for a, b in spans:
            blank[a:b] = ' ' * (b - a)
        rest = ''.join(blank)
        authors = {e.id for e in self.authors.values() if e.spans(rest)}
        authors |= {b.author for b in self.books if b.id in books and b.author}
        return books, authors


# ---------------------------------------------------------------------------------------------- counting
def hour_key(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime('%Y-%m-%dT%H')


def add(state, matcher, post):
    books, authors = matcher.match(post_text(post))
    t = post.get('time') or 0
    state['posts'] += 1
    state['first'] = min(state.get('first') or t, t) if t else state.get('first')
    if not (books or authors):
        return
    h = state['hours'].setdefault(hour_key(t), {'b': {}, 'a': {}})
    d = state['days'].setdefault(hour_key(t)[:10], {'b': {}, 'a': {}})
    for kind, ids in (('b', books), ('a', authors)):
        for i in ids:
            h[kind][i] = h[kind].get(i, 0) + 1
            d[kind][i] = d[kind].get(i, 0) + 1
            last = state['last'][kind]
            last[i] = max(last.get(i, 0), t)


def read_thread(state, matcher, no, since=None):
    """Counts the posts of thread `no` not counted yet. Returns its last_modified, or None if it is gone."""
    status, lm, data = get(f'/{BOARD}/thread/{no}.json', since)
    if status == 304:
        return 'same'
    if status == 404 or not data:
        return None
    t = state['threads'].get(str(no)) or {'max': 0}
    newest = t['max']
    for p in data.get('posts', []):
        if p['no'] > t['max']:
            add(state, matcher, p)
            newest = max(newest, p['no'])
    t['max'] = newest
    t['lm'] = max([p.get('time', 0) for p in data.get('posts', [])] + [t.get('lm', 0)])
    t['http'] = lm
    state['threads'][str(no)] = t
    return t


def run(state_dir):
    path = os.path.join(state_dir, 'state.json')
    try:
        state = json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        state = {}
    first_run = not state
    now = time.time()
    state.setdefault('started', int(now))
    for k, v in (('threads', {}), ('done', {}), ('hours', {}), ('days', {}), ('last', {'b': {}, 'a': {}}), ('posts', 0)):
        state.setdefault(k, v)
    matcher = Matcher()

    # 1. the board's threads, and which changed since the last run (nothing to do when the list itself is unchanged)
    status, lm, pages = get(f'/{BOARD}/threads.json', None if first_run else state.get('threads_http'))
    if status == 200:
        state['threads_http'] = lm
        live = {t['no']: t['last_modified'] for p in pages for t in p['threads']}
        state['live'] = sorted(live)
        for no, lmod in sorted(live.items(), key=lambda x: -x[1]):
            t = state['threads'].get(str(no))
            if t and t.get('seen_lm', 0) >= lmod:
                continue
            if requests_made[0] >= MAX_REQUESTS:
                break
            r = read_thread(state, matcher, no, (t or {}).get('http'))
            if r == 'same':
                t['seen_lm'] = lmod
            elif r:
                r['seen_lm'] = lmod
        # 2. threads that left the board since the last run: once more, for posts made since; then done with
        for no in [int(n) for n in list(state['threads']) if int(n) not in live]:
            if requests_made[0] >= MAX_REQUESTS:
                break
            read_thread(state, matcher, no, state['threads'][str(no)].get('http'))
            state['done'][str(no)] = int(now)
            state['threads'].pop(str(no), None)
    live = set(state.get('live', []))

    # 3. the archive: threads of the last few days that were never read here (the first run, or after a break)
    status, _, archive = get(f'/{BOARD}/archive.json')
    if status == 200 and archive:
        for no in sorted(archive, reverse=True):
            if str(no) in state['done'] or str(no) in state['threads'] or no in live:
                continue
            if requests_made[0] >= MAX_REQUESTS:
                break
            read_thread(state, matcher, no)
            state['done'][str(no)] = int(now)
            state['threads'].pop(str(no), None)

    # forget what no longer matters
    cutoff = hour_key(now - KEEP_HOURS * 3600)
    state['hours'] = {k: v for k, v in state['hours'].items() if k >= cutoff}
    state['done'] = {k: v for k, v in state['done'].items() if v > now - 30 * 86400}
    state['updated'] = int(now)
    state['requests_last_run'] = requests_made[0]

    tmp = path + '.tmp'
    json.dump(state, open(tmp, 'w', encoding='utf-8'), separators=(',', ':'))
    os.replace(tmp, path)
    publish(state, os.path.join(state_dir, 'lit4.json'), now, {'took': round(time.time() - now), 'requests': requests_made[0]})
    return state


# ---------------------------------------------------------------------------------------------- publishing
def publish(state, out, now, run_info=None):
    year = dt.datetime.fromtimestamp(now, dt.timezone.utc).year
    edges = {'d1': hour_key(now - 24 * 3600), 'd7': hour_key(now - 7 * 86400), 'd30': hour_key(now - 30 * 86400)}

    def totals(kind):
        n = {}
        for k, v in state['hours'].items():
            for i, c in v[kind].items():
                row = n.setdefault(i, {'d1': 0, 'd7': 0, 'd30': 0, 'y': 0, 'all': 0})
                for w, edge in edges.items():
                    if k > edge:
                        row[w] += c
        for k, v in state['days'].items():
            for i, c in v[kind].items():
                row = n.setdefault(i, {'d1': 0, 'd7': 0, 'd30': 0, 'y': 0, 'all': 0})
                row['all'] += c
                if k.startswith(str(year)):
                    row['y'] += c
        return n

    books = {b[0]: b for b in dictionary.BOOKS}
    authors = {a[0]: a for a in dictionary.AUTHORS}
    bt, at = totals('b'), totals('a')
    data = {
        'v': 1,
        'board': BOARD,
        'source': 'https://boards.4chan.org/lit/',
        'updated': int(now),
        'started': state['started'],
        'from': state.get('first'),
        'year': year,
        'posts': state['posts'],
        'run': run_info or {},            # this run: seconds taken and requests made (to see that it keeps up)
        'books': sorted(({'id': i, 't': books[i][1], 'by': authors[books[i][2]][1] if books[i][2] else '', 'n': n,
                          'last': state['last']['b'].get(i)} for i, n in bt.items() if i in books),
                        key=lambda r: (-r['n']['d7'], -r['n']['all'], r['t'])),
        'authors': sorted(({'id': i, 't': authors[i][1], 'n': n, 'last': state['last']['a'].get(i)}
                           for i, n in at.items() if i in authors),
                          key=lambda r: (-r['n']['d7'], -r['n']['all'], r['t'])),
    }
    tmp = out + '.tmp'
    json.dump(data, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, out)


if __name__ == '__main__':
    d = sys.argv[1] if len(sys.argv) > 1 else 'out'
    os.makedirs(d, exist_ok=True)
    s = run(d)
    print(f"posts counted: {s['posts']}, threads open: {len(s['threads'])}, requests this run: {requests_made[0]}")
