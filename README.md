# Hit the team

Create AI persons, seat a few at one room, and talk with all of them in one conversation.

```
python3 app.py      # then open http://127.0.0.1:7799
python3 test_app.py # tests, no AI calls
```

For an icon: `./make_app.sh` builds `~/Applications/Hit the team.app`, which starts `app.py` if needed and opens the page in its own window. Run it again if this folder moves.

No API keys and nothing to install: it uses the `claude` and `codex` commands with the subscriptions logged in on this Mac.

| Account | Login folder | Log in once |
|---|---|---|
| Claude (personal) | `~/.claude-personal` | `CLAUDE_CONFIG_DIR=~/.claude-personal claude auth login` |
| Codex company | `~/.codex` | `codex login` |
| Codex private | `~/.codex-private` | `mkdir -p ~/.codex-private && CODEX_HOME=~/.codex-private codex login` |

- `engine.py`: accounts and models, the internal prompts (room rules, personalities, the funny-serious and rough-polite sliders), the AI call. Add a language or a personality here.
- Account and model: each person has their own ("Account and model" in the person's form; the list shows what each login may use). The list at the top of a room sets one for everybody there; "Each their own model" goes back.
- Cost: a room keeps one Codex session per model, so after the first reply only the new lines count at full price. Changing a person, a slider or the language starts a new session (one full-price reply). The oldest messages are folded into a summary only after 120 messages (40 on Claude, which gets the talk again each time). Persons on different models need separate calls, so a mixed room costs more than a room with one model.
- Behaviour at the table draws on: I. Shalina, "Russian Feast: The Verbal Realisation of the Celebration Script" (Quaestio Rossica, 2023, recorded real table talk); loosely, Winograd, Steinley, Sher, "Searching for Mr. Hyde" (2015, four drunk types); the alcohol myopia theory of Steele and Josephs (1990).
- Voice (button at the top): lines are read aloud with the voices installed on this Mac; when there are too few, one voice is made into several persons (`say` + slower or faster playing); more Russian ones: System Settings → Accessibility → Spoken Content. Microphone (button by the message box): speech recognition of the browser; Chrome sends the sound to Google for it.
- Sessions: each reply is one short `claude`/`codex` command that ends by itself; nothing stays open. A Codex session is only a saved file for the cheap cache; it is deleted after an hour of silence, on reset and with the room.
- Kinds of room: `SCENES` in `engine.py` ("Drinks with friends", "Business meeting", "Seminar or discussion"). All that belongs to one kind stands there (rules, length of lines, how a pause is broken, what to remember, whether there are rounds of drinks); the rest of the app knows nothing about drinking or science. A new kind is one more entry. A team remembers its kind.
- Reset talk empties a room (messages, summary, rounds, Codex session); persons, sliders and the usage log stay.
- The room: a card per person with a photo (or a drawn face, the same for the same name) and a balloon with the latest phrase, own earlier phrases under it, the general conversation at the bottom. If nobody speaks for 15-35 s, someone breaks the pause, and they talk 3-10 rounds, another number every time, then wait for the user; not while the page is hidden or the user is typing.
- `store.py`: persons, teams, rooms, settings and the usage log, as JSON in `data/`. Persons and teams are in git; rooms, settings and the usage log are not.
- `app.py`: the local server, one turn of the talk, and folding old messages into the summary.
- `index.html`: the page.
- `try_talk.py`: a scripted evening to judge a model by reading: `python3 -u try_talk.py codex_company/gpt-6-luna Russian`.
