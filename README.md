# amznbk-data

Counts which books and authors /lit/ (the book board on 4chan) is talking about, for
[amznbk.com/lit4](https://amznbk.com/lit4).

**Source: [/lit/ on 4chan](https://boards.4chan.org/lit/)**, read through 4chan's public read-only
[JSON API](https://github.com/4chan/4chan-API). Not affiliated with 4chan.

## What it does

Every 10 minutes a GitHub Actions run (`.github/workflows/lit4.yml`):

1. reads the board's thread list, then each thread that changed since the last run, then the threads that left the
   board since then (once more, for their last posts). The first run also reads the board's archive, the threads of
   the last few days;
2. checks each new post for the books and authors in `dictionary.py`, and counts it once per book or author it names;
3. publishes `lit4.json` (and its own `state.json`) on the `data` branch, as a single commit replaced each time.

No post text is stored or published: only how many posts named each book or author, per hour. Hate and terror
propaganda is not in the dictionary, so it is never counted or shown.

## 4chan's API rules, kept

- At most one request a second (`GAP` in `collect.py` is 1.1 s), and at most 900 requests in a run.
- `If-Modified-Since` on every repeat request; a thread is fetched again only when the board says it changed.
- The source is named and linked wherever the counts are shown, the page is not called "4chan" anything, and it
  shows only counts, never 4chan's content.

## History

Counting began on 4 December 2026, with the threads 4chan's archive still held then (its last few days). Older years
are not counted: the /lit/ archives (Warosu, archived.moe) answer automated requests from GitHub's servers with a bot
check (see `probe.py` and the `probe` branch), and those are never worked around.

## lit4.json

```
{ "updated": unix time, "started": when counting began, "from": the oldest post counted, "year": 2026, "posts": n,
  "books":   [{ "id", "t": title, "by": author, "n": { "d1", "d7", "d30", "y", "all" }, "last": unix time }],
  "authors": [{ "id", "t": name, "n": { … }, "last": … }] }
```

`d1`, `d7` and `d30` are the last 24 hours, 7 days and 30 days; `y` is this calendar year; `all` is everything since
counting began. An author counts in a post that names them or one of their books.

## Matching

Aliases are whole words, matched without regard to case or accents. Titles that are also everyday words (an alias
starting with `=`, like `=The Road` or `=Stoner`) must be capitalised, and the ones marked `AMB` count only when the
post also names the author, or the title follows "read", "finished", "started" and the like. Author names inside
another writer's title don't count for them ("Kafka on the Shore" counts for Murakami, not Kafka).
