"""The same scripted evening on one account and model, in one language: python3 -u try_talk.py codex_company/gpt-6-luna Russian"""
import sys

import engine

ME = "Ilia"
PEOPLE = [
    {"name": "Vic", "sex": "man", "speciality": "drinking buddy", "personality": "storyteller", "serious": 2, "speech": 1,
     "details": "An old friend, simple and warm, loves toasts and teasing."},
    {"name": "Sam", "sex": "man", "speciality": "drinking buddy", "personality": "quiet one", "serious": 8, "speech": 4,
     "details": "A former sailor who has seen a lot and values honesty."},
    {"name": "Marina", "sex": "woman", "speciality": "chef", "personality": "cynic", "serious": 5, "speech": 7,
     "details": "Runs a small restaurant, sharp tongue, talks about food with passion."},
]
TURNS = [
    "So, we finally got together. I brought pickles, made them myself, first time in my life",
    "My cat sniffed them and moved in with the neighbour",  # a joke to answer
    "Oh yes, Vic, you are the great cook here, I remember your dumplings",  # irony
    "Marina, seriously, what did I do wrong with the pickles? They came out soft",  # one person asked
    "Sam, what did they feed you on the ship?",
    "I would not last a week on a ship, I get seasick in the bathtub",
    "Listen, robots will soon take all the jobs, what will we do?",  # a change of topic
    "So who is drinking to the cat tonight?",  # back to an early topic
    "Honestly, my father has been in hospital for two weeks. The doctors say nothing clear",  # it turns serious
    "I can't even call him properly, I don't know what to say",
]


def main(ai: str, language: str) -> None:
    messages, usages, session = [], [], None
    for turn in TURNS:
        messages.append({"from": ME, "text": turn})
        print(f"\n**{ME}:** {turn}")
        lines, usage, session = engine.reply(ai, [{**p, "ai": ai} for p in PEOPLE], messages, ME, language, session=session)
        messages += lines
        usages.append(usage)
        for m in lines:
            print(f"**{m['from']}:** {m['text']}")
    n = len(usages)
    print(f"\n{len(messages)} messages; per reply: " + ", ".join(f"{k} {sum(u[k] for u in usages) / n:.1f}" for k in ("input", "cached", "output", "seconds")))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
