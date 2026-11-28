# civic-md-monitor

Checks **civic.md** (Moldova's NGO and donor portal) every other day for new posts that mention artificial intelligence, and saves them in a small results file that a separate assistant reads and sorts.

## How it works

1. **On a timer (GitHub Actions, odd days of the month, 05:17 UTC).**
   `civic_monitor.py` reads the newest posts in three civic.md sections — **Achiziții** (up to 3 pages), **Angajări** (up to 2) and **Instruiri** (1). It keeps posts whose title, summary or full text contain one of the words in `keywords.json` (AI, IA, LLM, inteligență artificială). For each match it saves the post's own text and any deadline-looking sentences.
2. **Results** are committed back to this repository:
   - `results/latest.json` — what the latest run found
   - `results/latest.md` — the same, readable by a person
   - `results/history.jsonl` — one line per run: time, status, counts
   - `state/seen_ids.json` — post numbers already checked, so nothing is reported twice

The workflow can also be started by hand from the **Actions** tab ("Run workflow").

## Files

| File | What it is |
|---|---|
| `civic_monitor.py` | The script that reads civic.md |
| `keywords.json` | The words it looks for — edit freely, no code changes needed |
| `.github/workflows/civic-monitor.yml` | The timer: when and how the script runs |
| `requirements.txt` | The two libraries the script needs |
| `CHANGELOG.md` | Log of every change |

## Safety checks built in

- If a section's newest post is more than 10 days old, the page is treated as an **old copy** and the run is marked *partial*, so a stale page is never reported as "nothing new".
- If one section fails, the others still run and the failure is written into the results.
- Post text is read only from the post's own text block (`.desc-article`), never from sidebar cards about other posts.
- First run: reports matches from the last 7 days; after that, only posts not seen before.
- Pauses 2 seconds between downloads, to be polite to civic.md. Read-only: it never submits anything.

## Known limits

- Depends on civic.md's page layout as of November 2026. If the layout changes, runs are marked *partial* or *failed* rather than silently finding nothing.
- GitHub can start scheduled runs late or occasionally skip them.
- "Every other day" means odd days of the month; in 31-day months it runs on the 31st and the 1st back to back.
