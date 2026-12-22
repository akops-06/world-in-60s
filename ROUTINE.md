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

## Autonomous daily run (owner's standing order, Dec 22 2026)

The owner said: make 2 Reels a day on good stories and post them straight to
Instagram without asking. Each scheduled run makes ONE Reel, end to end:

1. `git pull`. Read `data/history.json`, `examples/` and `captions/` (the newest
   files show recent posts) so you never repeat a story posted in the last days.
2. Pick the story (rules above): big, talked about today, real footage you can
   fetch. A single big story, or 3-4 strong ones as a mixed Reel. Alternate
   topics across the day (not two political Reels in a row; mix in tech,
   science, sport, culture, viral moments).
3. Find footage with the repo tools (run them with `gh api -X POST
   repos/akops-06/world-in-60s/actions/workflows/<wf>.yml/dispatches -f ref=main ...`):
   - `commons-list.yml` (inputs[queries], `;`-separated, `img:` for photos)
   - `commons-frames.yml` (inputs[specs], e.g. `File:X.webm@0+120/5;URL:https://x.com/..@0+60/2`),
     then `git clone --depth 1 -b frames` and LOOK at the contact sheets.
   - `commons-transcribe.yml` (inputs[file], inputs[keywords]) for soundbite timing.
   Web clips: `URL:<x.com or TV clip page>@start+len#credit=Name,cx=..,cy=..,ch=..,z=..`.
   Web photos: `URL:<...jpg|png>#credit=Name,crop=x0,y0,x1,y1`.
   Commons: `File:Name.webm@start+len#cb=0.22` (cb crops a TV ticker; cx/z
   frame one person in a split screen). Old clips get "FILE FOOTAGE" automatically.
4. Write `examples/<slug>.json` (format of the recent examples) and
   `captions/<slug>.txt` (ends with `#Globe60sec #AIvoice`, credits the video
   sources). Validate with `python tools/validate_script.py`.
5. Commit, push to main, wait ~5 s, then render WITHOUT publishing:
   dispatch `daily-reel.yml` with `inputs[publish]=false` and
   `inputs[script]=examples/<slug>.json`.
6. When it succeeds, clone the `previews` branch, note its commit sha and the
   mp4 stamp, take ~20 stills with ffmpeg and LOOK at them. Check: the right
   people/places are on screen, speakers are framed, no other outlet's logo,
   subtitles match. If something is wrong, fix and re-render once at most
   (each render costs ~1,200 ElevenLabs characters).
7. Publish: dispatch `publish-preview.yml` with inputs sha, stamp,
   `caption_file=captions/<slug>.txt`, `via_url=1`; read "Permalink" in its log.
8. Copy the mp4 to `/mnt/project-files/reels-bot/yeni-tasarim/<slug>.mp4` if that
   folder exists. Finish with one line: title + permalink.

Never use the Anthropic API. If ElevenLabs has fewer than 2,500 characters
left (the render log prints "ElevenLabs characters left"), do not render;
say so instead.
