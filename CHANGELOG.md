# Changelog

All changes to civic-md-monitor, newest first.

## 2026-11-28 — diagnostic note for empty pages

- A run started by hand at 21:04 UTC (third run within ~20 minutes) read 0 posts in all three sections, with no error: civic.md answered, but the pages held no posts. The run was correctly marked "failed". At the same time, civic.md showed normal pages from a home connection, so the likely cause is civic.md limiting GitHub's computers after many downloads in a short time.
- Added: if page 1 of a section holds no posts, the script waits 60 seconds and tries once more. A run two minutes later (21:06 UTC) read all sections normally, so the problem was temporary.
- Added: when page 1 still holds no posts, or a download fails, the results now record what was received (HTTP status, size, page title, first words of the text). The readable summary says "no posts found on the page" instead of "looks like an old copy".

## 2026-11-28 — fix page-by-page reading

- First live run (28 Nov, started by hand): status ok, lists fresh (newest posts 27–28 Nov), 56 new posts in the last 7 days, 1 match.
- Found: civic.md's own `?start=` page links are unreliable. For Achiziții, `?start=40` began in the middle of page 2 (15 repeats) and `?start=60` then skipped posts from 17–18 Nov. A unique extra tag in the address did not help, so it is not a caching issue.
- Fix: pages are now read with `?limitstart=` instead. Checked on the live site: Achiziții pages 1–4 give 80 different posts in strict order, with no repeats and no gaps.

## 2026-11-28 — first upload

- Uploaded to GitHub.
- Script reads civic.md Achiziții (up to 3 pages), Angajări (up to 2) and Instruiri (1); keeps posts mentioning AI, IA, LLM or inteligență artificială (incl. "inteligenței artificiale") in the title, summary or full text; saves `results/latest.json`, `results/latest.md`, `results/history.jsonl`; remembers checked posts in `state/seen_ids.json`.
- Checked against the live site on 25 Nov 2026: list pages hold 20 posts each in `<article>` blocks with the expected link pattern; post text sits in `.desc-article`.
- Fixed before upload: on a post page the `<article>` blocks are sidebar cards for other posts. The script now reads only `.desc-article`, and reports an error instead of reading the wrong text if that block is missing.
- Deadline hints now match whole words only; kept text per match raised to 6,000 characters.
- Old-copy check: a section whose newest post is over 10 days old is retried once and, if still old, reported as not read properly.
- Timer: odd days of the month at 05:17 UTC, plus manual start. Job time limit 20 minutes (the first run opens ~100 posts).
