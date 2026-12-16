# Scheduled Claude session: write today's Reel script

This runs on the Claude subscription (no API credits). You only write the
script; GitHub Actions makes the video and posts it when the file is pushed.

1. Read `data/history.json` (stories already covered) and the two prompts in
   `bot/research.py`: `RESEARCH_PROMPT` and `SCRIPT_PROMPT` for a daily Reel,
   or `WEEKLY_RESEARCH_PROMPT` and `WEEKLY_SCRIPT_PROMPT` when this run is the
   weekly recap. Follow them exactly: they are the editorial rules.
2. Research with web search (at most about 6 searches). Pick ONE story by
   global importance. Never a story that is already in the history.
3. Write the script as JSON matching the `ReelScript` model in
   `bot/research.py` (for the weekly recap set `"category": "WEEKLY"`).
   Save it as `queue/YYYY-MM-DD_HHMM.json` (UTC time now).
4. Run `python tools/validate_script.py queue/<file>.json` and fix until OK
   (`pip install pydantic` if needed).
5. Commit only that file with message `Queue: <title>` and push to `main`
   (`git pull --rebase origin main` first). Do nothing else in the repo.

- Captions end with "Voiceover: AI-generated" (Instagram AI-label rule).
- Write names in plain English spelling on screen and in narration (Erdogan, not Erdoğan; Turkiye/Turkey, not Türkiye).
