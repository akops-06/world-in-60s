"""Find the day's biggest global story and turn it into a ~60 second Reel script.

Step 1: Claude searches the web and picks ONE story (skipping recently covered ones).
Step 2: Claude converts its research notes into a strict JSON script.
"""

from __future__ import annotations

import datetime as dt

import anthropic
from pydantic import BaseModel, Field

MODEL = "claude-opus-5-5"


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


class Beat(BaseModel):
    on_screen: str = Field(description="Key point shown big on screen, max 6 words")
    narration: str = Field(description="Voice-over for this beat, 2-3 short sentences")
    visual: Visual = Field(description="What to show during this beat. Must show exactly what is being said: "
                           "the person, place or thing named in this beat, or this event itself")


class ReelScript(BaseModel):
    category: str = Field(description="One word topic label, e.g. GEOPOLITICS, TECH, ECONOMY, SPACE, CLIMATE")
    title: str = Field(description="Punchy on-screen headline, max 8 words")
    title_visual: Visual = Field(description="Opening shot: usually the event itself, or its main person")
    hook: str = Field(description="First spoken line, max 15 words. Must create curiosity in the first 2 seconds")
    beats: list[Beat] = Field(description="4-5 beats: what happened, key details, background, why it matters globally")
    soundbite: Soundbite | None = Field(
        default=None,
        description="Optional: a key person whose own words about THIS story (any language) should be heard. "
                    "Only if they spoke publicly about it in the last few days")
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
bizarre or surprising event that went viral worldwide, a cultural moment...
Judge by: how many people worldwide care, how surprising it is, and how
much it is being reported and shared right now.

The audience is international. Skip purely local news that matters only
inside one country (a local crime, local politics, local celebrity gossip),
unless it has gone viral or made headlines worldwide.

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
must be 140-155 words.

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
- If a soundbite is set, an ~10 second clip of that person speaking will be
  played (with English subtitles) after the first beat, so the narration
  should lead into it (e.g. "Here is what he said.").

Research notes:
{notes}"""


def _research(client: anthropic.Anthropic, today: str, recent: list[str]) -> str:
    recent_txt = "\n".join(f"- {r}" for r in recent) or "- (none)"
    messages = [{"role": "user", "content": RESEARCH_PROMPT.format(today=today, recent=recent_txt)}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 10}]

    for _ in range(5):  # resume pause_turn a few times at most
        with client.messages.stream(
            model=MODEL,
            max_tokens=32000,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            tools=tools,
            messages=messages,
        ) as stream:
            response = stream.get_final_message()

        if response.stop_reason == "refusal":
            raise RuntimeError(f"Research refused: {response.stop_details}")
        if response.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": response.content})

    notes = "\n".join(b.text for b in response.content if b.type == "text").strip()
    if not notes:
        raise RuntimeError("Research step returned no text")
    return notes


def _script(client: anthropic.Anthropic, notes: str) -> ReelScript:
    response = client.messages.parse(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": SCRIPT_PROMPT.format(notes=notes)}],
        output_format=ReelScript,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"Script step failed: stop_reason={response.stop_reason}")
    return response.parsed_output


def build_script(today: dt.date, recent: list[str]) -> tuple[ReelScript, str]:
    client = anthropic.Anthropic()
    notes = _research(client, today.strftime("%A, %d %B %Y"), recent)
    return _script(client, notes), notes
