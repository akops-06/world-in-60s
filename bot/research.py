"""Find the day's biggest global story and turn it into a ~60 second Reel script.

Step 1: Claude searches the web and picks ONE story (skipping recently covered ones).
Step 2: Claude converts its research notes into a strict JSON script.
"""

from __future__ import annotations

import datetime as dt

import anthropic
from pydantic import BaseModel, Field

import os

# Cost control: research needs judgement + web search, the JSON step is simple formatting.
RESEARCH_MODEL = os.getenv("RESEARCH_MODEL") or "claude-sonnet-5-5"
SCRIPT_MODEL = os.getenv("SCRIPT_MODEL") or "claude-haiku-5-5"
MAX_SEARCHES = int(os.getenv("MAX_SEARCHES") or 5)
PRICES = {  # $ per million tokens (input, output)
    "claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
}


def _log_cost(step: str, model: str, usage) -> float:
    pin, pout = PRICES.get(model, (4.0, 20.0))
    tin = (usage.input_tokens or 0) + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * 1.25 \
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * 0.1
    searches = getattr(getattr(usage, "server_tool_use", None), "web_search_requests", 0) or 0
    cost = tin * pin / 1e6 + usage.output_tokens * pout / 1e6 + searches * 0.01
    print(f"[cost] {step}: {model} in={usage.input_tokens} out={usage.output_tokens} "
          f"searches={searches} ~${cost:.3f}")
    return cost


VISUAL_KINDS = "event, person, place, thing"


class Visual(BaseModel):
    kind: str = Field(description="'event' = footage of THIS news event itself (only used if shot in the last "
                      "few days); 'person' = a named person (a file photo of them is shown); 'place' = a named "
                      "place/building/city; 'thing' = an object/vehicle/technology (e.g. F-35, Starship)")
    query: str = Field(description="Wikimedia Commons search terms, 2-5 words, English. For 'event' include the "
                       "event name and year, e.g. 'G20 Miami summit 2026'. For 'person' just the full name.")


class Soundbite(BaseModel):
    speaker: str = Field(description="Who speaks, e.g. 'Giorgia Meloni'")
    video_query: str = Field(description="Wikimedia Commons search for a video of this person speaking about "
                             "THIS story in the last few days, e.g. 'Meloni press conference December 2026'")
    after_beat: int = Field(default=1, description="The soundbite plays after this beat (1 = after the first)")
    context: str = Field(default="", description="Only for an older, exactly chosen 'File:...' clip: where and "
                         "when it was said, shown on screen, e.g. 'ANKARA, JULY 2026'")
    lines: list[tuple[float, float, str]] = Field(default_factory=list, description="Optional hand-checked "
                         "English subtitles (start, end, text), seconds from the clip start; skips transcription")


class Beat(BaseModel):
    on_screen: str = Field(description="Key point shown big on screen, max 6 words")
    narration: str = Field(description="Voice-over for this beat, 2-3 short sentences")
    visual: Visual = Field(description="What to show during this beat. Must show exactly what is being said: "
                           "the person, place or thing named in this beat, or this event itself")


class ReelScript(BaseModel):
    format: str = Field(default="narrated", description="'narrated' = voice-over explainer; 'clip' = no "
                        "voice-over: one speech by a newsmaker with its original audio and English subtitles "
                        "(needs a free-licence video of that speech, e.g. US government or EU footage)")
    category: str = Field(description="One word topic label, e.g. GEOPOLITICS, TECH, ECONOMY, SPACE, CLIMATE")
    title: str = Field(description="Punchy on-screen headline, max 8 words")
    title_visual: Visual = Field(description="Opening shot: usually the event itself, or its main person")
    hook: str = Field(description="First spoken line, max 15 words. Must create curiosity in the first 2 seconds")
    beats: list[Beat] = Field(default_factory=list, description="4-5 beats (weekly recap: one per story, 5-6): what happened, key details, background, why it matters globally")
    soundbite: Soundbite | None = Field(
        default=None,
        description="Optional: a key person whose own words about THIS story (any language) should be heard. "
                    "Only if they spoke publicly about it in the last few days")
    extra_soundbites: list[Soundbite] = Field(default_factory=list, description="More soundbites, each placed "
                                              "after its own beat")
    outro: str = Field(description="Closing line, max 15 words: a forward-looking point, then 'Follow for more.'")
    source_name: str = Field(description="Main outlet the facts come from, e.g. Reuters")
    source_url: str
    caption: str = Field(description="Instagram caption: 2-3 line summary of the story")
    hashtags: list[str] = Field(description="8-12 relevant hashtags without the # sign")


RESEARCH_PROMPT = """Today is {today}. You are the editor of "Globe 60sec" (@globe60sec), an
English-language Instagram account that explains ONE big global story per Reel
in about 60 seconds.

Search the web and pick the ONE story from the last 24 hours that the whole
world is talking about, or will be: the story people would stop scrolling for.
There is no fixed topic list. It can be anything with global reach: politics,
a war, a summit, a billionaire's move, a tech or AI breakthrough, a space
mission, a scientific discovery, a market crash, a disaster, a record, a
bizarre or surprising event that went viral worldwide, a cultural moment,
sport (football, the World Cup, Champions League, F1, Olympics, tennis, NBA,
a record transfer or a star's big moment)... Sport only when it is big news
far beyond one country's fans.
Judge by: how many people worldwide care, how much it changes things, and
how much it is being reported right now.

Priority: hard news with real consequences comes first: wars and
ceasefires (e.g. Ukraine, the Middle East), a change of government or leader,
elections, summits (G20, NATO, UN), major decisions by world leaders,
sanctions and trade wars, markets. No country or leader gets priority: the
whole world counts equally, ranked only by global importance. Pick a disaster, a quirky
viral story or a celebrity story only when nothing of that weight happened.

The audience is international (mostly US, UK, Europe). Skip purely local news
that matters only inside one country or region (a local crime, a factory
accident, local politics, local celebrity gossip), even if it is tragic,
unless it is a top headline on the world front pages of several major
international outlets at the same time. Test: would most people in New York,
London and Mumbai have heard of it today? If not, pick something else.

Recently covered (do NOT pick these or the same story again):
{recent}
Keep the feed varied: avoid picking the same kind of story many times in a row.

Rules:
- Only use a story confirmed by at least one major outlet (Reuters, AP, BBC,
  Bloomberg, The Guardian, Al Jazeera, NYT, FT, etc.). Cross-check key facts.
- Stay strictly factual and neutral. No opinions, no speculation, no loaded
  wording. Attribute claims to who made them.
- The story must be from the last 24-48 hours.

Write detailed notes: what happened, key numbers and names, background
context, why it matters for the world, what happens next, and the source
outlet with its URL."""

SCRIPT_PROMPT = """Turn these research notes into a script for a 55-60 second
vertical news Reel in English. The full spoken text (hook + all beats + outro)
must be 130-145 words (it must fit in under 60 seconds).

- The hook must make people stop scrolling in the first 2 seconds: a striking
  fact, number or question. No "Hello" or "Today we...".
- Beats flow like a story: what happened, the key details, the background,
  why it matters globally.
- Spoken text must sound natural when read by a text-to-speech voice: short
  sentences, no URLs, no abbreviations a TTS voice would mispronounce.
- Keep every fact exactly as in the notes. Neutral tone.
- Visuals must be REAL footage or photos and must never mislead: each beat
  shows exactly the person, place, thing or event its narration talks about.
  Never ask for footage of a different or older event to illustrate this one.
- Sports: match and broadcast footage is copyrighted and will not be found.
  Use 'person' visuals for the players and coaches, 'place' for stadiums and
  'event' only for the opening shot.
- If a soundbite is set, an ~10 second clip of that person speaking will be
  played (with English subtitles) after the first beat, so the narration
  should lead into it (e.g. "Here is what he said.").

Research notes:
{notes}"""


WEEKLY_RESEARCH_PROMPT = """Today is {today}. You are the editor of "Globe 60sec" (@globe60sec), an
English-language Instagram account about the world's biggest stories.

Make this week's recap: search the web and pick the 5 or 6 biggest global
stories of the last 7 days, the ones the whole world talked about. Mix the
kinds of story (politics, conflict, economy, tech, science, space, sport,
culture, viral moments). Skip purely local news.

Stories we posted this week (useful hints, but choose by global impact):
{recent}

Rules:
- Only stories confirmed by major outlets (Reuters, AP, BBC, Bloomberg, The
  Guardian, Al Jazeera, NYT, FT, etc.). Cross-check key facts.
- Strictly factual and neutral. Attribute claims to who made them.

For each story write short notes: what happened, the day, key names and
numbers, why it matters, and the source outlet with its URL. Order them
from biggest to smallest."""

WEEKLY_SCRIPT_PROMPT = """Turn these notes into a script for a weekly recap Reel
in English, 75-90 seconds long. The full spoken text (hook + all beats + outro)
must be 190-220 words.

- title: "THE WEEK IN 60" style headline, max 8 words.
- hook: max 15 words, a striking line about the week. No "Hello".
- One beat per story (5-6 beats). on_screen names the story in max 5 words.
  narration is 2 short sentences: what happened and why it matters.
- No soundbite.
- Visuals must be REAL photos and must never mislead. Most stories are
  several days old, so prefer 'person' (the main person), 'place' or 'thing'
  visuals; use 'event' only for something from the last 2 days. Sports match
  footage is copyrighted: use the player as a 'person' visual.
- source_name / source_url: the outlet of the biggest story.
- Short sentences, nothing a TTS voice would mispronounce. Keep every fact
  exactly as in the notes. Neutral tone.
- outro: max 15 words, ending with 'Follow for more.'

Notes:
{notes}"""


def _research(client: anthropic.Anthropic, today: str, recent: list[str], weekly: bool = False) -> str:
    recent_txt = "\n".join(f"- {r}" for r in recent) or "- (none)"
    prompt = WEEKLY_RESEARCH_PROMPT if weekly else RESEARCH_PROMPT
    messages = [{"role": "user", "content": prompt.format(today=today, recent=recent_txt)}]
    messages[0]["content"] += (f"\n\nBudget: use at most {MAX_SEARCHES} web searches. Start with one broad "
                               "search of today's world headlines, then verify the chosen story.")
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": MAX_SEARCHES}]

    for _ in range(2):  # resume pause_turn once at most
        with client.messages.stream(
            model=RESEARCH_MODEL,
            max_tokens=12000,
            thinking={"type": "adaptive"},
            output_config={"effort": "low"},
            tools=tools,
            messages=messages,
        ) as stream:
            response = stream.get_final_message()
        _log_cost("research", RESEARCH_MODEL, response.usage)

        if response.stop_reason == "refusal":
            raise RuntimeError(f"Research refused: {response.stop_details}")
        if response.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": response.content})

    notes = "\n".join(b.text for b in response.content if b.type == "text").strip()
    if not notes:
        raise RuntimeError("Research step returned no text")
    return notes


def _script(client: anthropic.Anthropic, notes: str, weekly: bool = False) -> ReelScript:
    prompt = WEEKLY_SCRIPT_PROMPT if weekly else SCRIPT_PROMPT
    response = client.messages.parse(
        model=SCRIPT_MODEL,
        max_tokens=8000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt.format(notes=notes)}],
        output_format=ReelScript,
    )
    _log_cost("script", SCRIPT_MODEL, response.usage)
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"Script step failed: stop_reason={response.stop_reason}")
    return response.parsed_output


def build_script(today: dt.date, recent: list[str], weekly: bool = False) -> tuple[ReelScript, str]:
    client = anthropic.Anthropic()
    notes = _research(client, today.strftime("%A, %d %B %Y"), recent, weekly)
    return _script(client, notes, weekly), notes
