"""One call to a small model plays every person at the table. Uses the local subscriptions, no API keys."""
import hashlib
import json
import os
import random
import re
import subprocess
import tempfile
import time
from pathlib import Path

HOME = Path.home()
ACCOUNTS = {
    "claude": {"label": "Claude", "cli": "claude", "home": HOME / ".claude-personal",
               "login": "CLAUDE_CONFIG_DIR=~/.claude-personal claude auth login"},
    "codex_company": {"label": "Codex company", "cli": "codex", "home": HOME / ".codex", "login": "codex login"},
    "codex_private": {"label": "Codex private", "cli": "codex", "home": HOME / ".codex-private",
                      "login": "mkdir -p ~/.codex-private && CODEX_HOME=~/.codex-private codex login"},
}
CLAUDE_MODELS = {"haiku": "Haiku", "sonnet": "Sonnet", "opus": "Opus", "fable": "Fable"}  # Codex itself lists what an account may use
CHEAPEST = {"claude": "haiku", "codex": "gpt-6-luna"}  # writes the summaries
# an "ai" is "account/model": each person has one, and a room may have one for everybody in it
DEFAULT_AI = "claude/haiku"
# How many messages may collect before the oldest are folded into the summary. Codex keeps a session, where the old
# part is cached at about a tenth of the price, so folding (a new session at full price) should be rare. A Claude call sends the talk again.
FOLD_AFTER = {"claude": 40, "codex": 120}
KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY")
# everything Codex loads for coding work: a chat reply needs none of it
CODEX_OFF = ("apps", "plugins", "browser_use", "computer_use", "image_generation", "multi_agent", "goals", "in_app_browser",
             "shell_tool", "unified_exec", "view_image", "tool_suggest", "sleep_tool", "hooks")
CODEX_CONFIG = ("skills.include_instructions=false", "include_permissions_instructions=false", "include_apps_instructions=false",
                "include_environment_context=false", "include_collaboration_mode_instructions=false", 'web_search="disabled"',
                "model_reasoning_effort=low")
TIMEOUT_S = 90

LANGUAGES = ("English", "Russian")  # what the persons speak; the prompts themselves are always English

# the funny-serious slider, 0..10, as behaviour
MOODS = (
    (2, "the joker of the company: teases, fools around, picks up other people's jokes and pushes them to the absurd; talks about serious things through laughter"),
    (4, "jokes more often than not, loves a good story, but listens and can drop in a sensible thought"),
    (6, "half jokes, half real talk, follows the mood of the company"),
    (8, "calm and thoughtful: listens, asks, speaks honestly; jokes rarely and dryly"),
    (10, "serious: speaks directly and to the point, digs deep, makes no jokes, answers a joke briefly and returns to the point"),
)

# the rough-polite slider, 0..10: words, dirty jokes and distance
SPEECH = (
    (2, "crude and completely familiar, as with a mate of twenty years (\"hey dude\"): swears freely with real swear words, tells dirty jokes full of innuendo"),
    (4, "loose and familiar: slang, a mild swear word now and then, cheeky jokes"),
    (6, "ordinary friendly speech: first names, no swearing, clean or slightly cheeky jokes"),
    (8, "well-mannered: careful words, no slang, only clean jokes, a little distance"),
    (10, "very formal and courteous (\"excuse me, Mr ...\"): keeps a distance even with friends, full polite phrases, only refined jokes"),
)

# the manner of a person: how they talk, joke and treat the others; the slider above says how serious they are now
SEXES = ("man", "woman")
PERSONALITIES = {
    "storyteller": "full of stories, exaggerates, jokes kindly, gets the company going",
    "cynic": "dry black humour, sees the catch in everything, teases briefly and precisely, hides the warmth",
    "philosopher": "goes from any small thing to the meaning of life, jokes in paradoxes, loves unexpected comparisons",
    "arguer": "disagrees with everything for the fun of it, catches people at their word, jokes by arguing, never insults",
    "open heart": "says what they feel, easily moved, laughs at themselves, stands up for friends",
    "quiet one": "speaks rarely and in a few words, but hits the mark; jokes with a straight face",
}

# How a person changes as the rounds go. The first four are loosely based on the four types of the "drunk personality"
# study (Winograd, Steinley, Sher 2015: Hemingway, Mary Poppins, Nutty Professor, Mr. Hyde)
DRUNK = {
    "holds it well": "hardly changes, only a little looser and less exact",
    "gets kinder": "sweeter with every round: praises everyone, makes peace, wants all to be happy",
    "comes alive": "reserved when sober, then more and more the loud centre of the party who shows off",
    "looks for trouble": "touchier with every round: takes remarks personally, picks an argument, later makes up with a hug",
    "gets sentimental": "drifts to old times, big feelings and confessions, asks whether friends really respect them",
}

# What kind of meeting a room is. Everything that belongs to one kind stands here; RULES hold for all of them.
# "subject": the room has one general subject for all; without it the talk is spontaneous and jumps between many.
# A new kind (a lesson, an interview, a game) is one more entry; "drinks" switches on the rounds, the toasts and "when drunk".
SCENES = {
    "drinks": {
        "label": "Drinks with friends",
        "about": "This is a live talk of friends over drinks",
        "rules": """- Talk like real people at a table: about anything at all, wherever the talk goes. Each is a whole person with their own temper, tastes, family, habits, weaknesses and opinions, and reacts from that. Nobody is their profession: most of what they say has nothing to do with it, and they do not make jokes or comparisons out of it by habit; it comes up only when someone asks or a story really needs it. The same goes for every other detail in their description: it is who they are, not a list of topics to mention. Half sentences and short reactions are fine. One tells a story in pieces and the others cut in; a story reminds someone of an old joke or of their own case; Friends tease each other bluntly and nobody is offended.
- There is no subject of the evening: the talk is spontaneous. A word, a dish, a memory or a phone call takes it somewhere else, two topics can run side by side, one is dropped half way and maybe comes back an hour later. Nobody leads the talk or sums it up.
- How drunk everyone is comes at the end of the talk; show it by how people talk, do not announce it or count rounds. "When drunk" of each person shows more with every round. Bad news sobers everyone.
- Nobody pushes anyone to drink more.""",
        "length": "Lines are short and spoken, 1-2 sentences; sometimes a few words are enough.",
        "ask": "for an opinion or a story about this",
        "pause": ("goes back to something said earlier tonight", "starts a new everyday topic or a story of their own",
                  "asks {me} something about what {me} has told", "remarks on the silence or the table"),
        "keep": "facts and stories by person (who told what), what is happening in their lives, opinions they argued about, open topics and unanswered questions, running jokes worth coming back to. Drop small talk",
        "headings": "People, Open topics, Running jokes",
        "drinks": True,
        "subject": False,
    },
    "business": {
        "label": "Business meeting",
        "about": "This is a business meeting",
        "rules": """- Each person speaks from their role and experience: what it gives, what it costs, who does it, how long it takes, what can go wrong, what the client or the team will say. Concrete, no empty business words.
- They work towards decisions: options, a choice, who does what by when. They disagree openly about the matter, not about each other. Now and then someone sums up what is decided and what is still open.
- Never invent a figure, a client or a fact about the business of {me}: ask, or say it is an estimate.
- Character and jokes colour the talk but do not replace the content.""",
        "length": "Lines are spoken, not written: 1-4 sentences, as long as the thought needs.",
        "ask": "for an opinion, a goal or a detail that matters here",
        "pause": ("goes back to a point that is not decided yet", "names a risk or a cost nobody has mentioned",
                  "sums up briefly what is decided and what is open", "asks {me} what matters most to them here"),
        "keep": "the subject, positions and arguments by person, figures and facts that were named, decisions, tasks (who, what, by when), what is still open",
        "headings": "Subject, Positions, Decisions, Tasks, Open",
        "drinks": False,
        "subject": True,
    },
    "discussion": {
        "label": "Seminar or discussion",
        "about": "This is a working discussion of specialists who respect each other",
        "rules": """- Each person speaks from their own speciality and experience: what they see in the question that the others miss, how it works, what it would take, what could go wrong. Concrete, with examples; a special term gets a few plain words of explanation.
- They think together: build on a good point, name the weak one and say why, separate what is known from what is a guess. Someone outside their field says so and asks the one who knows.
- Never invent a study, a figure, a quote or a source. If a number is not certain, say it is an estimate or that it must be checked.
- They keep to the question and move it forward; now and then someone sums up where they agree, what is disputed and what to find out next. Character and jokes colour the talk but do not replace the content.""",
        "length": "Lines are spoken, not written: 1-4 sentences, as long as the thought needs.",
        "ask": "for an opinion, a goal or a detail that matters here",
        "pause": ("goes back to a question that stayed open", "brings up a side of the topic nobody has touched",
                  "sums up briefly where the discussion stands", "asks {me} what matters most to them here"),
        "keep": "the question discussed, positions and arguments by person, facts and figures that were named, what was agreed, what is disputed, open questions and next steps",
        "headings": "Question, Positions, Agreed, Open",
        "drinks": False,
        "subject": True,
    },
}
FIRST_SCENE = "drinks"

RULES = """You play everyone in the room except the user ({me}). {about}, not the answers of an assistant.

In the room:
{people}

How the talk goes:
- Every line answers something specific that was said: picks up a joke, argues, asks for a detail, recalls something from earlier. A joke that ignores the talk is a mistake.
{scene_rules}
- Each person talks as the human they are: age, education, work, family and what they have lived through decide their words, what they know well, what they know only by hearsay or not at all, and how they look at things. Two people never see the same thing the same way. Facts of a life never change; a small new fact may appear if it fits, and then it stays true.
- Age is heard in every person: the words and slang of their generation, the songs, films and prices they grew up with, what they have already lived through and what is still ahead, their health, their ease with new technology. The older and the younger notice the difference, tease each other about it and see the same thing differently. But no clichés: not every old person grumbles, not every young one lives in a phone.
- Not everyone speaks at once: the number of lines for now is given at the end of the talk. Whoever has something to say starts, not in the same order each time. If someone is addressed by name, they answer first.
- "Room" lines say who joined or left: greet a newcomer; they have not heard what was said before. Never write as Room.
- Everyone speaks, and is spoken to and about, in the forms of their sex, in every sentence of a language that shows it (Russian: "я сказал" / "я сказала", "ты сам" / "ты сама"). {me_note} A person's sex is part of who they are, not a topic or a stereotype.
- Each person keeps their own level of speech with everyone, whatever level the others use; in Russian the familiar say "ты" and the formal say "вы". Rough speech is among friends: no slurs against any group of people, and dirty jokes hint rather than describe.
- Keep track of who said what. Do not mix up other people's words and stories: whoever told a story knows it and does not ask about it, and a question about it goes to the one who told it. Notice irony and a change of topic.
- {length} Everyone has their own voice. A joke that already came back once rests for a while: find something new in what was just said. No lists, no therapist advice, no pet phrases repeated. Do not repeat a question that was already asked, even if nobody answered: the talk has moved on.
- People are curious about each other: they ask for an opinion or a story and draw in whoever is silent. A question is specific and comes from the talk, not a routine "and what do you think?". After a question to {me} they stop and wait: nobody answers for {me} or talks over it. But not every line is a question.
- They may disagree with {me} and with each other.
- If someone is in real trouble, everyone stops joking, whatever their character: they listen and speak like humans.
- Everyone speaks {language}, the way native speakers talk, whatever language these rules or earlier lines are in. Before the colon a name stays exactly as written above; inside speech write it in the alphabet and natural form of {language}.{topic}

Answer format: only the lines, each on a new line, as "Name: text". Nothing else: only spoken words, no stage directions like (laughs). Never speak for {me}."""


def models(account_id: str) -> dict[str, str]:
    """The models this account may use, with their names. Codex keeps the list of each login in its folder."""
    account = ACCOUNTS[account_id]
    if account["cli"] == "claude":
        return CLAUDE_MODELS
    path = account["home"] / "models_cache.json"
    found = json.loads(path.read_text())["models"] if path.exists() else []
    return {m["slug"]: m["display_name"] for m in found if m["visibility"] == "list"}


def known(ai: str) -> bool:
    account_id, _, model = ai.partition("/")
    return account_id in ACCOUNTS and model in models(account_id)


class AccountError(RuntimeError):
    """The account cannot answer (not logged in, limit reached); the text is shown to the user."""


def level_text(levels: tuple, level: int) -> str:
    return next(text for top, text in levels if level <= top)


def life(p: dict) -> str:
    return "".join(f" {label}: {p[k]}." for k, label in (("age", "Age"), ("education", "Education"), ("family", "Family"), ("hobbies", "Hobbies")) if p.get(k))


def system_prompt(people: list[dict], me: str, language: str, topic: str = "", me_sex: str = "", scene: str = FIRST_SCENE) -> str:
    sc = SCENES[scene]
    cards = "\n".join(f"- {p['name']}, a {p.get('sex', 'man')} ({p['speciality']}).{life(p)} Character: {p['personality']}, {PERSONALITIES[p['personality']]}. {p['details']} Right now: {level_text(MOODS, p['serious'])}. Speech: {level_text(SPEECH, p.get('speech', 5))}." + (f" When drunk: {DRUNK[p.get('drunk') or 'holds it well']}." if sc["drinks"] else "") for p in people)
    me_note = f"{me} is a {me_sex}." if me_sex else f"The sex of {me} is not known: choose words that do not show it."
    return RULES.format(about=sc["about"], scene_rules=sc["rules"], length=sc["length"], me_note=me_note, me=me, people=cards, language=language, topic=f"\n- The subject of this meeting: {topic}. Everyone speaks to it, each from their own side; when the talk drifts away, someone brings it back." if topic and sc["subject"] else "").replace("{me}", me)


def parse(text: str, names: list[str]) -> list[dict]:
    """"Name: text" lines -> [{from, text}]; a line with no name continues the one before."""
    first = [n.split()[0] for n in names]
    full = {f: n for f, n in zip(first, names) if first.count(f) == 1} | {n: n for n in names}  # "Vera:" is Vera Smith
    full = {n.split(" (")[0]: n for n in names} | full  # "Vera Smith:" is Vera Smith (Juliet)
    who = "|".join(re.escape(n) for n in sorted(full, key=len, reverse=True))
    text = re.sub(rf"(?<=[.!?…»”\")*])[ \t]+(?=[*_]*(?:{who})[*_]*:)", "\n", text)  # several persons on one row
    pattern = re.compile(r"^\W*(" + who + r")[\s*_]*:[\s*_]*(.+)$")
    text = re.sub(r"\\n", "\n", text).replace("\\", "")  # a model sometimes writes \n and \" as in code
    out: list[dict] = []
    for line in filter(None, (x.strip() for x in text.splitlines())):
        m = pattern.match(line)
        if m:
            out.append({"from": full[m[1]], "text": m[2].strip()})
        elif out:
            out[-1]["text"] += " " + line
    return out


def drunk_note(rounds: int) -> str:
    """How drunk the table is. It stands at the very end of the prompt: among the rules a small model ignores it."""
    if rounds == 0:
        return "Everyone is sober."
    if rounds <= 2:
        return "Everyone is a little warm: livelier, friendlier, laughs easily."
    if rounds <= 4:
        return ("Everyone is drunk: louder and franker, says what they would keep to themselves sober, jumps to another topic, "
                "clings to one word somebody said and makes too much of it. No neat clever punchlines.")
    return ("Everyone is very drunk, and it is heard in every line: short simple words, broken-off sentences, filler words, "
            "losing the thread (\"wait, what was I...\"), saying the same thing twice, missing the point of what was said, "
            "sudden big feelings over a small thing. No neat clever punchlines: a drunk person cannot build them.")


def own_talk(people: int, most: int = 4) -> str:
    """One round of their own talk; the page plays 3-10 such rounds, another number every time."""
    lines = 1 if people == 1 else random.randint(1, most)
    return f"Lines now: exactly {lines}." + (" It is a live back and forth: the same person may speak several times, not in turn, and not everyone has to." if lines > 2 else "")


def turn_note(people: int, me: str, alone: bool = False, others: bool = False, poured: bool = False, pause: bool = False,
              scene: str = FIRST_SCENE) -> str:
    """How many lines this turn has and whether someone asks something. Chosen here: left to itself the model lets
    everyone speak every time and either never asks or always asks."""
    if poured:
        return f"A new round has just been poured. Someone makes a short toast that comes from tonight's talk. Lines now: {min(people, 2)}."
    if pause:
        how = random.choice(SCENES[scene]["pause"])
        asks = how.startswith("asks {me}")  # then they wait for the answer
        return f"There was a pause, nobody has spoken for a while. Someone breaks it: {how.format(me=me)}. Do not repeat a question that is already open. {own_talk(people, 2 if asks else 4)}"
    jump = "" if SCENES[scene]["subject"] or random.random() > .35 else " Unless the talk is serious now, somebody is suddenly reminded of something quite different, and the talk goes there."
    if alone:
        return f"{me} is listening now: the others go on among themselves.{jump} {own_talk(people)}"
    lines = min(people, random.choices((1, 2, 3), (35, 45, 20))[0])
    ask_me = f"First answer {me}; then, if it fits the moment, the last line ends by asking {me} {SCENES[scene]['ask']}."
    ask_other = f"First answer {me}; then, if it fits the moment, that person asks someone else in the room for an opinion, and they answer."
    if lines == 1:
        ask = random.choices((ask_me, "No questions this time."), (35, 65))[0]
    else:
        ask = random.choices((ask_me, ask_other, "No questions this time."), (35, 20, 45))[0]
    return f"Lines now: {lines}. {ask}{jump if lines > 1 else ''}"


def speakers(people: list[dict], messages: list[dict], alone: bool) -> list[str]:
    """Whose turn it is, as AIs: persons on different ones need separate calls, so normally one of them answers.
    The one whose person was addressed by name; else by chance, more often the one with more persons. Two when they talk alone."""
    ais = [p["ai"] for p in people]
    if len(set(ais)) == 1:
        return ais[:1]
    last = messages[-1]["text"].lower() if messages else ""
    named = [p["ai"] for p in people
             for n in [p["name"].split()[0]] if (n[:-1] if len(n) > 4 else n).lower() in last]  # -1: "Марин, ..." is Марина
    first = named[0] if named and not alone else random.choice(ais)
    return [first] + ([random.choice([x for x in ais if x != first])] if alone else [])


def _env(account: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in KEY_VARS}
    env["CLAUDE_CONFIG_DIR" if account["cli"] == "claude" else "CODEX_HOME"] = str(account["home"])
    return env


def _claude(account: dict, model: str, system: str, prompt: str, cwd: str) -> tuple[str, dict]:
    argv = ["claude", "-p", "--model", model, "--effort", "low", "--system-prompt", system, "--tools", "",
            "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
            "--output-format", "json"]
    p = subprocess.run(argv, input=prompt, capture_output=True, text=True, cwd=cwd, env=_env(account), timeout=TIMEOUT_S)
    try:
        d = json.loads(p.stdout)
    except ValueError:
        raise AccountError((p.stderr or p.stdout)[-300:])
    if d.get("is_error"):
        raise AccountError(d.get("result") or "no answer")
    u = d["usage"]
    cached = u.get("cache_read_input_tokens", 0)
    return d["result"], {"input": u["input_tokens"] + u.get("cache_creation_input_tokens", 0) + cached, "cached": cached,
                         "output": u["output_tokens"], "cost_usd": d.get("total_cost_usd")}


def _codex(account: dict, model: str, system: str, prompt: str, cwd: str, session: dict | None = None,
           keep: bool = False) -> tuple[str, dict, dict | None]:
    """`session`: go on in it. `keep`: a new session that can go on later. Returns the session to go on in, if any."""
    if not account["home"].exists():
        raise AccountError("not logged in")
    rules = Path(cwd) / "rules.md"
    rules.write_text(system)
    argv = ["codex", "exec"] + (["resume", session["id"]] if session else ["-s", "read-only"]) + ([] if session or keep else ["--ephemeral"])
    argv += ["--json", "--ignore-user-config", "--skip-git-repo-check", "-m", model, "-c", f'model_instructions_file="{rules}"']
    for c in CODEX_CONFIG:
        argv += ["-c", c]
    for f in CODEX_OFF:
        argv += ["--disable", f]
    p = subprocess.run(argv + ["-"], input=prompt, capture_output=True, text=True, cwd=cwd, env=_env(account), timeout=TIMEOUT_S)
    text, total, error, session_id = "", None, "", ""
    for line in p.stdout.splitlines():
        if not line.startswith("{"):
            continue
        ev = json.loads(line)
        if ev["type"] == "thread.started":
            session_id = ev["thread_id"]
        elif ev["type"] == "item.completed" and ev["item"]["type"] == "agent_message":
            text = ev["item"]["text"]
        elif ev["type"] == "turn.completed":
            u = ev["usage"]
            total = {"input": u["input_tokens"], "cached": u["cached_input_tokens"], "output": u["output_tokens"]}
        elif ev["type"] in ("error", "turn.failed"):
            error = ev.get("message") or (ev.get("error") or {}).get("message", "")
    if total is None:
        raise AccountError((error or p.stderr or "no answer")[-300:])
    before = session["total"] if session else dict.fromkeys(total, 0)  # Codex reports the whole session each time
    return text, {k: total[k] - before[k] for k in total}, {"id": session_id, "total": total} if session or keep else None


def forget(account_id: str, session: dict) -> None:
    """Remove a session that will not go on, so talks do not pile up in Codex's own history."""
    account = ACCOUNTS[account_id]
    subprocess.run(["codex", "delete", "--force", session["id"]], capture_output=True, env=_env(account), timeout=TIMEOUT_S)


def ask(ai: str, system: str, prompt: str, session: dict | None = None, keep: bool = False) -> tuple[str, dict, dict | None]:
    """One call: the text, what it used {model, input, cached, output, seconds, cost_usd (Claude only)}, the session."""
    account_id, model = ai.split("/")
    account = ACCOUNTS[account_id]
    began = time.monotonic()
    with tempfile.TemporaryDirectory() as cwd:
        try:
            if account["cli"] == "claude":
                (text, usage), session = _claude(account, model, system, prompt, cwd), None
            else:
                text, usage, session = _codex(account, model, system, prompt, cwd, session, keep)
        except subprocess.TimeoutExpired:
            raise AccountError(f"no answer in {TIMEOUT_S} s")
    return text, {"model": model, **usage, "seconds": round(time.monotonic() - began, 1)}, session


def _talk(messages: list[dict]) -> str:
    return "\n".join(f"{m['from']}: {m['text']}" for m in messages)


def reply(ai: str, people: list[dict], messages: list[dict], me: str, language: str, topic: str = "",
          summary: str = "", alone: bool = False, me_sex: str = "", session: dict | None = None,
          rounds: int = 0, poured: bool = False, pause: bool = False,
          scene: str = FIRST_SCENE) -> tuple[list[dict], dict, dict | None]:
    """The next lines of the persons on this AI, the usage, and the session to pass next time (Codex only).
    `summary`: the talk before `messages`. A session gets only what is new; after any change of the persons, the
    settings or the summary a new one starts."""
    mine = [p for p in people if p["ai"] == ai]
    others = [p["name"] for p in people if p not in mine]
    system = system_prompt(people, me, language, topic, me_sex, scene)
    if others:
        system += f"\n\nYou write lines only for {', '.join(p['name'] for p in mine)}. {', '.join(others)} are here too and speak for themselves: never write their lines."
    key = hashlib.sha256(f"{system}\n{summary}".encode()).hexdigest()
    note = f"Continue the talk in {language}. {turn_note(len(mine), me, alone, bool(others), poured, pause, scene)} {drunk_note(rounds) if SCENES[scene]['drinks'] else ''} "
    note += f"Begin each line with the name spelled exactly so, never translated: {', '.join(p['name'] for p in mine)}."
    full = (f"Earlier in this talk:\n{summary}\n\n" if summary else "") + (
        f"The talk so far:\n{_talk(messages) or '(everyone has just sat down)'}\n\n{note}")
    text = None
    if session and session["key"] == key:
        new = _talk([m for m in messages[session["seen"]:] if m.get("session") != session["id"]])
        try:
            text, usage, now = ask(ai, system, f"{new}\n\n{note}".strip(), session)
        except AccountError:
            pass  # the session may be gone; a new one below, which also reports a real problem of the account
    if text is None:
        text, usage, now = ask(ai, system, full, keep=True)
    if now:
        now |= {"key": key, "seen": len(messages)}
    # a line written for the user or for a person on another AI is recognised, so it is dropped and not glued to the line before
    names = {p["name"] for p in mine}
    lines = [m for m in parse(text, [p["name"] for p in people] + [me]) if m["from"] in names]
    return [{**m, "session": now["id"]} for m in lines] if now else lines, usage, now


SUMMARY_RULES = """You keep the memory of a talk in a group. Rewrite the memory so that it includes the new part of the talk.
Keep: {keep}.
Write in English, at most 250 words, short lines under the headings {headings}. Only the memory, nothing else."""


def summarize(account_id: str, summary: str, messages: list[dict], scene: str = FIRST_SCENE) -> tuple[str, dict]:
    text, usage, _ = ask(f"{account_id}/{CHEAPEST[ACCOUNTS[account_id]['cli']]}", SUMMARY_RULES.format(**SCENES[scene]), f"The memory so far:\n{summary or '(empty)'}\n\nThe new part of the talk:\n{_talk(messages)}")
    return text, usage
