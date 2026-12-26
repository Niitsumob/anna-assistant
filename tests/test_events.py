import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from anna import events as E  # noqa: E402


class Encoding(unittest.TestCase):
    def test_event_is_one_line_with_the_prefix(self):
        line = E.encode("progress", role="黑羊", run=3)
        self.assertTrue(line.startswith("@anna "))
        self.assertNotIn("\n", line)
        self.assertEqual(json.loads(line[6:]), {"kind": "progress", "role": "黑羊", "run": 3})

    def test_chinese_is_kept_readable(self):
        self.assertIn("黑羊", E.encode("progress", role="黑羊"))

    def test_line_breaks_inside_values_stay_on_one_line(self):
        line = E.encode("note", text="第一行\n第二行")
        self.assertNotIn("\n", line)
        self.assertEqual(E.decode(line).data["text"], "第一行\n第二行")

    def test_round_trip(self):
        event = E.decode(E.encode("reward", name="核心", count=2, tags=["a", "b"]))
        self.assertEqual(event, E.Event("reward", {"name": "核心", "count": 2, "tags": ["a", "b"]}))

    def test_event_without_data(self):
        self.assertEqual(E.decode(E.encode("done")), E.Event("done", {}))


class Decoding(unittest.TestCase):
    def test_ordinary_lines_are_not_events(self):
        for line in ("", "[任务] 开始", "  @anna {\"kind\":\"x\"}", "@anna", "@annax {}", "@ANNA {\"kind\":\"x\"}"):
            self.assertIsNone(E.decode(line), line)

    def test_broken_events_are_treated_as_ordinary_lines(self):
        for line in ("@anna ", "@anna {", "@anna not json", "@anna [1,2]", "@anna 5", "@anna null",
                     "@anna {}", '@anna {"kind":""}', '@anna {"kind":5}', '@anna {"state":"down"}'):
            self.assertIsNone(E.decode(line), line)


class Emitting(unittest.TestCase):
    def test_writes_when_enabled(self):
        lines = []
        emit = E.Emitter(enabled=True, write=lines.append)
        emit("progress", run=1)
        emit.key("down", 0x25)
        emit.mouse("up")
        self.assertEqual([E.decode(line) for line in lines], [
            E.Event("progress", {"run": 1}), E.Event("key", {"state": "down", "vk": 0x25}),
            E.Event("mouse", {"state": "up"})])

    def test_silent_when_disabled(self):
        lines = []
        emit = E.Emitter(enabled=False, write=lines.append)
        emit("progress", run=1)
        emit.key("down", 0x25)
        emit.mouse("down")
        self.assertEqual(lines, [])

    def test_enabled_only_when_the_interface_asked_for_events(self):
        for value, expected in (("1", True), ("0", False), ("true", False), (None, False)):
            with mock.patch.dict(os.environ):
                os.environ.pop(E.ENV, None)
                if value is not None:
                    os.environ[E.ENV] = value
                self.assertEqual(E.Emitter().enabled, expected, value)

    def test_default_output_is_standard_output_flushed(self):
        with mock.patch("builtins.print") as fake:
            E.Emitter(enabled=True)("done")
        fake.assert_called_once_with('@anna {"kind":"done"}', flush=True)


class Held(unittest.TestCase):
    def setUp(self):
        self.held = E.HeldInputs()

    def key(self, state, vk):
        return self.held.feed(E.Event("key", {"state": state, "vk": vk}))

    def test_tracks_keys(self):
        self.assertTrue(self.key("down", 0x25))
        self.key("down", 0x41)
        self.key("up", 0x25)
        self.assertEqual(self.held.keys, {0x41})

    def test_unknown_state_leaves_a_held_key_alone(self):
        self.key("down", 0x41)
        self.key("hold", 0x41)
        self.key(None, 0x41)
        self.assertEqual(self.held.keys, {0x41})

    def test_releasing_a_key_that_was_not_held_is_harmless(self):
        self.key("up", 0x41)
        self.assertEqual(self.held.keys, set())

    def test_bad_key_events_are_swallowed_but_not_recorded(self):
        for state, vk in (("down", 0), ("down", 256), ("down", -1), ("down", "65"), ("down", 65.0),
                          ("down", True), ("down", None), ("hold", 65), (None, 65)):
            self.assertTrue(self.key(state, vk), (state, vk))
        self.assertEqual(self.held.keys, set())
        self.assertTrue(self.held.feed(E.Event("key", {})))

    def test_range_limits(self):
        self.key("down", 1)
        self.key("down", 255)
        self.assertEqual(self.held.keys, {1, 255})

    def test_tracks_the_mouse(self):
        self.assertTrue(self.held.feed(E.Event("mouse", {"state": "down"})))
        self.assertTrue(self.held.mouse)
        self.held.feed(E.Event("mouse", {"state": "sideways"}))
        self.assertTrue(self.held.mouse)
        self.held.feed(E.Event("mouse", {"state": "up"}))
        self.assertFalse(self.held.mouse)

    def test_other_events_are_passed_on(self):
        self.assertFalse(self.held.feed(E.Event("progress", {"state": "down", "vk": 65})))
        self.assertEqual((self.held.keys, self.held.mouse), (set(), False))

    def test_release_lets_go_of_everything_once(self):
        self.key("down", 0x41)
        self.key("down", 0x25)
        self.held.feed(E.Event("mouse", {"state": "down"}))
        calls = []
        self.held.release(lambda vk: calls.append(("key", vk)), lambda: calls.append("mouse"))
        self.assertEqual(calls, ["mouse", ("key", 0x25), ("key", 0x41)])
        self.held.release(lambda vk: calls.append(("key", vk)), lambda: calls.append("mouse"))
        self.assertEqual(len(calls), 3)

    def test_release_with_nothing_held_does_nothing(self):
        calls = []
        self.held.release(calls.append, lambda: calls.append("mouse"))
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
