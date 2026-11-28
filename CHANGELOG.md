# Changelog

All changes to civic-md-monitor, newest first.

## 2026-11-28 — first upload

- Uploaded to GitHub.
- Script reads civic.md Achiziții (up to 3 pages), Angajări (up to 2) and Instruiri (1); keeps posts mentioning AI, IA, LLM or inteligență artificială (incl. "inteligenței artificiale") in the title, summary or full text; saves `results/latest.json`, `results/latest.md`, `results/history.jsonl`; remembers checked posts in `state/seen_ids.json`.
- Checked against the live site on 25 Nov 2026: list pages hold 20 posts each in `<article>` blocks with the expected link pattern; post text sits in `.desc-article`.
- Fixed before upload: on a post page the `<article>` blocks are sidebar cards for other posts. The script now reads only `.desc-article`, and reports an error instead of reading the wrong text if that block is missing.
- Deadline hints now match whole words only; kept text per match raised to 6,000 characters.
- Old-copy check: a section whose newest post is over 10 days old is retried once and, if still old, reported as not read properly.
- Timer: odd days of the month at 05:17 UTC, plus manual start. Job time limit 20 minutes (the first run opens ~100 posts).
