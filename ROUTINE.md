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

- Captions disclose the AI narration with a #AIvoice hashtag at the end of the hashtags (Meta AI-disclosure rule, kept low-key; the footage itself is real).
- Write names in plain English spelling on screen and in narration (Erdogan, not Erdoğan). Keep "Türkiye" as written: the TTS say-as map in `bot/tts.py` makes it sound right.

## Editorial rules from the owner (permanent)

- Schedule: morning, midday and evening posts. Topics are yours to choose.
- Pick "event" news people are talking about today (politics, leaders, viral
  moments, clashes, scandals), not documentary-style or week-old stories.
  Global: no country or leader gets priority. Mix in light/viral, sport, art.
- REAL footage of the event only. Never show other footage as if it were this
  story. Older footage only with place and date on screen (FILE FOOTAGE).
  Creators' / outlets' clips are allowed with the source credited on screen,
  but never with another outlet's logo visible (crop it out).
- When someone speaks in the story (a leader, a minister...), use their own
  clip with original audio and English subtitles (`soundbite`, or
  `extra_soundbites` with hand-checked `lines`) instead of narrating the quote.
- Length follows the story: a small story is combined with other stories in
  one video; a medium one is a single video; a big one is a single, longer
  video. Never pad with filler to reach a length; never cut a strong story short.
- Flowing anchor narration that connects topics. No numbered "1, 2, 3" lists
  and no listicle titles. Short names in narration (Erdogan, not Recep Tayyip
  Erdogan).
- Voice: ElevenLabs Michael Dan, stability 0.65, style 0, speed 1.15.
- End with one question to the viewer before "Follow for more."

## Picking stories (lessons from the owner's reviews)

- Ask: is this big, and would people around the world talk about it today?
  Small incidents (e.g. two planes clipping tails on a taxiway, 3 minor
  injuries) are dropped, unless they turn out to be a big story.
- Good mix for a "week in review": one tech or crime story with a hook (a
  $200M Nvidia chip heist), one ruling that touches everyone (EU's record
  TikTok fine), one human story with emotional footage (POW swap, freed
  prisoners hugging their families).
- Only pick stories with real event footage you can actually fetch. Find it
  yourself; never ask the owner for links. Where to look: X posts embedded in
  news articles (WebFetch the article and list x.com/status links), the
  official accounts of the people involved (ombudsmen, ministries, police),
  local TV clip pages (e.g. foxla.com/video/...), and Commons for file photos.
  Euronews mp4 links are refused from GitHub Actions; t.me links often fail.
- Show the lineup to the owner before spending voice credits.
