import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import app
import engine
import store

USED = {"model": "m", "input": 100, "cached": 40, "output": 10, "seconds": 1.0}


class RoomTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(store, "DATA", Path(folder.name))
        patch.start()
        self.addCleanup(patch.stop)

    def room(self):
        return store.new_room("Friday", ["vic"], "")

    def test_parse_reads_names_bold_and_continued_lines(self):
        got = engine.parse("Vic: Hi: you\n**Sam:** Yes.\nand more\n\nСаня: Да", ["Vic", "Sam", "Саня"])
        self.assertEqual(got, [{"from": "Vic", "text": "Hi: you"}, {"from": "Sam", "text": "Yes. and more"}, {"from": "Саня", "text": "Да"}])

    def test_long_evening_is_folded_and_nothing_is_lost(self):
        t = self.room()
        store.add_messages(t["id"], [{"from": "Vic", "text": str(i)} for i in range(41)])
        with mock.patch.object(engine, "summarize", return_value=("memory", USED)) as s:
            app.fold(t["id"], "claude")
        self.assertEqual([m["text"] for m in s.call_args[0][2]], [str(i) for i in range(21)])
        t = store.room(t["id"])
        self.assertEqual((t["summary"], t["folded"], len(t["messages"])), ("memory", 21, 41))
        with mock.patch.object(engine, "reply", return_value=([{"from": "Vic", "text": "ok"}], USED, None)) as r:
            app.say(t["id"], "hello")
        self.assertEqual([m["text"] for m in r.call_args[0][2]], [str(i) for i in range(21, 41)] + ["hello"])
        self.assertEqual(r.call_args[0][6], "memory")

    def test_session_gets_only_what_is_new_until_something_changes(self):
        people = [{**store.FIRST, "ai": "codex_company/m"}]
        with mock.patch.object(engine, "ask") as ask:
            ask.return_value = ("Vic: hi", USED, {"id": "s1", "total": {}})
            talk = [{"from": "Ilia", "text": "one"}]
            lines, _, session = engine.reply("codex_company/m", people, talk, "Ilia", "English")
            talk += lines + [{"from": "Ilia", "text": "two"}]
            _, _, session = engine.reply("codex_company/m", people, talk, "Ilia", "English", session=session)
            self.assertTrue(ask.call_args[0][2].startswith("Ilia: two\n\nContinue"))
            engine.reply("codex_company/m", [{**people[0], "speech": 9}], talk, "Ilia", "English", session=session)
            self.assertIn("Ilia: one\nVic: hi\nIlia: two", ask.call_args[0][2])
            self.assertEqual(len(ask.call_args[0]), 3)

    def test_poured_rounds_are_counted_and_reach_the_prompt(self):
        t = self.room()
        with mock.patch.object(engine, "ask", return_value=("Vic: cheers", USED, None)) as ask:
            app.say(t["id"], "", pour=True)
            t, _ = app.say(t["id"], "", pour=True)
        self.assertEqual([m["text"] for m in t["messages"]], ["Round 1 is poured", "cheers", "Round 2 is poured", "cheers"])
        self.assertIn(engine.drunk_note(2), ask.call_args[0][2])

    def test_reset_empties_the_talk_and_keeps_the_persons(self):
        t = self.room()
        kept = {"id": "s1", "key": "k", "seen": 1, "total": {}}
        store.change_room(t["id"], lambda x: x.update(messages=[{"from": "Ilia", "text": "hi"}], summary="old", folded=1, rounds=3,
                                                      sessions={"codex_company/gpt-6-luna": kept}))
        with mock.patch.object(app, "forget") as forget:
            r = app.answer("POST", f"/api/rooms/{t['id']}/reset", {}, {})
        self.assertEqual((r["messages"], r["summary"], r["folded"], r["rounds"], r["sessions"]), ([], "", 0, 0, {}))
        self.assertEqual(r["people"], t["people"])
        forget.assert_called_once_with("codex_company/gpt-6-luna", kept)

    def test_several_persons_on_one_row_are_split(self):
        got = engine.parse("Витёк: Хрустит, как «Жига». Колян: Просила эвакуатор. Саня: Доехал сам. Я спросил Колян.", ["Витёк", "Колян", "Саня"])
        self.assertEqual([m["from"] for m in got], ["Витёк", "Колян", "Саня"])
        self.assertEqual(got[2]["text"], "Доехал сам. Я спросил Колян.")

    def test_only_a_room_with_drinks_knows_about_drinking(self):
        t = store.new_room("Lab", ["vic"], "Batteries", scene="discussion")
        self.assertEqual(store.save_team("Lab", t["id"])["scene"], "discussion")
        store.add_messages(t["id"], [{"from": "Ilia", "text": "hm"}])
        with mock.patch.object(engine, "ask", return_value=("Vic: so", USED, None)) as ask:
            for text, pause in (("", False), ("", True), ("why?", False)):
                app.say(t["id"], text, pause=pause)
                _, system, prompt = ask.call_args[0][:3]
                self.assertNotRegex((system + prompt).replace("drinking buddy", "").replace(store.FIRST["details"], ""), r"(?i)\b(drunk|drink|toast|sober|rounds?|evening|tonight|table)\b")
        store.add_messages(t["id"], [{"from": "Ilia", "text": str(i)} for i in range(130)])
        with mock.patch.object(engine, "ask", return_value=("memory", USED, None)) as ask:
            app.fold(t["id"], "codex_company")
        self.assertIn("Positions", ask.call_args[0][1])
        self.assertIn("When drunk", engine.system_prompt([store.FIRST], "Ilia", "English"))

    def test_a_person_with_a_surname_is_known_by_first_name(self):
        names = ["Вера Извилина", "Марк Дублин"]
        self.assertEqual([m["from"] for m in engine.parse("Вера: Да.\nМарк Дублин: Нет.", names)], names)
        people = [{"name": names[0], "ai": "claude/opus"}, {"name": names[1], "ai": "claude/haiku"}]
        self.assertEqual(engine.speakers(people, [{"text": "Вера, а ты?"}], False), ["claude/opus"])

    def test_the_life_of_a_person_reaches_the_prompt(self):
        p = store.save_person({**store.FIRST, "name": "Life", "age": "44", "family": "divorced, a son", "hobbies": "chess"})
        text = engine.system_prompt([p], "Ilia", "English")
        self.assertIn("Age: 44. Family: divorced, a son. Hobbies: chess. Character", text)

    def test_a_meeting_has_a_subject_and_a_drinking_talk_jumps(self):
        with self.assertRaises(store.Invalid):
            store.new_room("Plan", ["vic"], " ", scene="business")
        self.assertIn("The subject of this meeting: New shop.", engine.system_prompt([store.FIRST], "Ilia", "English", "New shop", scene="business"))
        self.assertNotIn("{", engine.system_prompt([store.FIRST], "Ilia", "English", "New shop", scene="business"))
        with mock.patch.object(engine.random, "random", return_value=0):
            self.assertIn("something quite different", engine.turn_note(3, "Ilia", alone=True))
            self.assertNotIn("something quite different", engine.turn_note(3, "Ilia", alone=True, scene="business"))

    def test_rounds_of_their_own_talk_differ(self):
        for kind in ({"alone": True}, {"pause": True}):
            lengths = {int(re.search(r"exactly (\d+)", engine.turn_note(4, "Ilia", **kind))[1]) for _ in range(400)}
            self.assertEqual(lengths, set(range(1, 5)))
        self.assertIn("exactly 1.", engine.turn_note(1, "Ilia", alone=True))

    def test_sessions_of_silent_rooms_are_closed_and_the_talk_stays(self):
        quiet, busy = self.room(), self.room()
        for t, at in ((quiet, "2026-01-01T00:00:00+00:00"), (busy, store.now())):
            store.change_room(t["id"], lambda x: x.update(messages=[{"from": "Ilia", "text": "hi"}], updated=at, sessions={"codex_company/gpt-6-luna": {"id": t["id"]}}))
        with mock.patch.object(app, "forget") as forget:
            app.close_idle()
        self.assertIn(mock.call("codex_company/gpt-6-luna", {"id": quiet["id"]}), forget.call_args_list)
        self.assertNotIn(mock.call("codex_company/gpt-6-luna", {"id": busy["id"]}), forget.call_args_list)
        self.assertEqual(len(store.room(quiet["id"])["messages"]), 1)
        self.assertNotIn("sessions", store.room(quiet["id"]))
        self.assertIn("sessions", store.room(busy["id"]))

    def test_conversations_belong_to_their_team(self):
        ann = store.add_persons({"name": "Ann", "sex": "woman", "speciality": "poet", "personality": "cynic"})[0]
        first = store.new_room("One", ["vic", ann["id"]], "")
        team = store.save_team("Poets", first["id"])
        second, same, other = store.new_room("Two", ["vic", ann["id"]], "", team["id"]), store.new_room("Three", ["vic", ann["id"]], ""), store.new_room("Four", [ann["id"]], "")
        store.leave(second["id"], "vic")
        of = {r["id"]: r["team"] for r in app.state()["rooms"]}
        self.assertEqual([of[r["id"]] for r in (first, second, same, other)], [team["id"]] * 3 + [""])

    def test_a_name_may_come_without_its_brackets(self):
        got = engine.parse("Ann Lee: Do you agree? Vera Smith: Yes.\nVera: Really.\nVera Smith (Juliet): I do.", ["Ann Lee", "Vera Smith (Juliet)"])
        self.assertEqual([m["from"] for m in got], ["Ann Lee"] + ["Vera Smith (Juliet)"] * 3)

    def test_backslashes_of_the_model_are_dropped(self):
        got = engine.parse('Vic: He said \\"hi\\"\\nLena: Well\\', ["Vic", "Lena"])
        self.assertEqual([m["text"] for m in got], ['He said "hi"', "Well"])

    def test_someone_breaks_a_pause(self):
        with mock.patch.object(engine, "ask", return_value=("Vic: so", USED, None)) as ask:
            app.say(self.room()["id"], "", pause=True)
        self.assertIn("There was a pause", ask.call_args[0][2])

    def test_photo_stays_out_of_the_prompt(self):
        photo = "data:image/jpeg;base64,AAAA"
        p = store.save_person({**store.FIRST, "name": "Pic", "photo": photo})
        self.assertEqual(p["photo"], photo)
        self.assertNotIn(photo, engine.system_prompt([p], "Ilia", "English"))
        with self.assertRaises(store.Invalid):
            store.save_person({**store.FIRST, "name": "Bad", "photo": "http://x/y.png"})

    def test_lines_written_for_others_are_dropped(self):
        people = [store.FIRST, {**store.FIRST, "name": "Olga", "ai": "claude/sonnet"}]
        with mock.patch.object(engine, "ask", return_value=("Vic: a\nOlga: b\nIlia: c\nVic: d", USED, None)):
            lines, _, _ = engine.reply("claude/haiku", people, [], "Ilia", "English")
        self.assertEqual([m["text"] for m in lines], ["a", "d"])

    def test_mixed_models_answer_by_who_was_addressed(self):
        people = [{"name": "Vic", "ai": "claude/haiku"}, {"name": "Марина", "ai": "claude/opus"}]
        for text, level in (("Марин, а ты?", "claude/opus"), ("vic, and you?", "claude/haiku")):
            self.assertEqual(engine.speakers(people, [{"text": text}], False), [level])
        self.assertEqual(sorted(engine.speakers(people, [], True)), ["claude/haiku", "claude/opus"])

    def test_each_person_on_their_own_ai_unless_the_room_has_one(self):
        ann = store.add_persons({**store.FIRST, "name": "Ann", "ai": "claude/opus"})[0]
        t = store.new_room("Mixed", ["vic", ann["id"]], "")
        with mock.patch.object(engine, "ask", return_value=("Vic: a\nAnn: b", USED, None)) as ask:
            app.say(t["id"], "")
            self.assertEqual({c[0][0] for c in ask.call_args_list}, {"claude/haiku", "claude/opus"})
            for ai, used in (("claude/sonnet", ["claude/sonnet"]), ("", ["claude/opus"])):
                ask.reset_mock()
                app.answer("PUT", f"/api/rooms/{t['id']}/ai", {}, {"ai": ai})
                app.say(t["id"], "Ann, and you?")
                self.assertEqual([c[0][0] for c in ask.call_args_list], used)
        with self.assertRaises(store.Invalid):
            store.set_ai(t["id"], "claude/unknown")

    def test_a_dead_account_does_not_silence_the_others(self):
        ann = store.add_persons({**store.FIRST, "name": "Ann", "ai": "claude/opus"})[0]
        t = store.new_room("Mixed", ["vic", ann["id"]], "")
        def ask(ai, *_, **__):
            if ai == "claude/opus":
                raise engine.AccountError("OAuth session expired")
            return "Vic: a", USED, None
        with mock.patch.object(engine, "ask", side_effect=ask):
            t, error = app.say(t["id"], "")
        self.assertEqual([m["text"] for m in t["messages"]], ["a"])
        self.assertIn("claude auth login", error)

    def test_an_account_offers_only_its_own_models(self):
        with tempfile.TemporaryDirectory() as home:
            Path(home, "models_cache.json").write_text('{"models": [{"slug": "a", "display_name": "A", "visibility": "list"}, {"slug": "b", "display_name": "B", "visibility": "hide"}]}')
            with mock.patch.dict(engine.ACCOUNTS["codex_private"], home=Path(home)):
                self.assertEqual(engine.models("codex_private"), {"a": "A"})
                self.assertTrue(engine.known("codex_private/a"))
                self.assertFalse(engine.known("codex_private/b"))

    def test_failed_account_keeps_the_message_and_says_how_to_log_in(self):
        t = self.room()
        with mock.patch.object(engine, "reply", side_effect=engine.AccountError("OAuth session expired")):
            t, error = app.say(t["id"], "hello")
        self.assertEqual([m["text"] for m in t["messages"]], ["hello"])
        self.assertIn("claude auth login", error)

    def test_changed_person_reaches_the_room_but_not_its_slider(self):
        t = self.room()
        store.add_messages(t["id"], [{"from": "Vic", "text": "a"}])
        store.set_level(t["id"], "vic", "serious", 9)
        store.save_person({**store.FIRST, "name": "Victor", "personality": "cynic", "serious": 1}, "vic")
        t = store.room(t["id"])
        seat = t["people"][0]
        self.assertEqual((seat["name"], seat["personality"], seat["serious"], t["messages"][0]["from"]), ("Victor", "cynic", 9, "Victor"))

    def test_several_persons_from_one_template(self):
        store.add_persons({**store.FIRST, "name": "Kolya, Misha,"})
        self.assertEqual([(p["name"], p["personality"]) for p in store.persons()], [(n, "storyteller") for n in ("Vic", "Kolya", "Misha")])
        with self.assertRaises(store.Invalid):
            store.add_persons({**store.FIRST, "name": "Gena, Vic"})
        self.assertEqual(len(store.persons()), 3)

    def test_same_name_is_refused(self):
        for name in ("vic", "Ilia", "room"):
            with self.assertRaises(store.Invalid):
                store.save_person({**store.FIRST, "name": name})

    def test_people_come_and_go_and_the_others_notice(self):
        sam = store.save_person({**store.FIRST, "name": "Sam"})
        t = self.room()
        store.add_messages(t["id"], [{"from": "Vic", "text": "a"}])
        store.invite(t["id"], ["vic", sam["id"]])
        t = store.leave(t["id"], "vic")
        self.assertEqual([p["name"] for p in t["people"]], ["Sam"])
        self.assertEqual([m["text"] for m in t["messages"]], ["a", "Sam joined", "Vic left"])
        with self.assertRaises(store.Invalid):
            store.leave(t["id"], sam["id"])

    def test_team_comes_with_its_sliders(self):
        sam = store.save_person({**store.FIRST, "name": "Sam", "serious": 4})
        old = store.new_room("Friday", ["vic", sam["id"]], "")
        store.set_level(old["id"], "vic", "serious", 9)
        store.set_level(old["id"], "vic", "speech", 0)
        team = store.save_team("Drinkers", old["id"])
        new = store.new_room("Saturday", ["vic", sam["id"]], "", team["id"])
        self.assertEqual({p["name"]: (p["serious"], p["speech"]) for p in new["people"]}, {"Vic": (9, 0), "Sam": (4, 2)})
        alone = store.new_room("Sunday", [sam["id"]], "")
        self.assertEqual([p["serious"] for p in store.invite(alone["id"], ["vic"], team["id"])["people"]], [4, 9])
        store.set_level(old["id"], "vic", "serious", 1)
        self.assertEqual(store.save_team("drinkers", old["id"])["id"], team["id"])
        store.delete_person("vic")
        self.assertEqual([t["people"] for t in store.teams()], [{sam["id"]: {"serious": 4, "speech": 2}}])

    def test_usage_by_period_and_after_a_deleted_room(self):
        t = self.room()
        store.log_usage(t, "claude", "reply", {**USED, "cost_usd": 0.5})
        with mock.patch.object(store, "now", return_value=(datetime.now(timezone.utc) - timedelta(days=10)).isoformat()):
            store.log_usage(t, "codex_company", "reply", USED)
        store.delete_room(t["id"])
        self.assertEqual(store.usage_since(7)["total"], {"input": 100, "cached": 40, "output": 10, "calls": 1, "cost_usd": 0.5})
        self.assertEqual((store.usage_since(0)["total"]["calls"], len(store.usage_since(0)["accounts"])), (2, 2))


if __name__ == "__main__":
    unittest.main()
