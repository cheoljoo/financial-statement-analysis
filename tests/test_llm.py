import json
import unittest

import llm


def stream(*events):
    return "\n".join(json.dumps(e, ensure_ascii=False) for e in events)


def result(answer, status="SUCCESS"):
    return {"event": "result", "result": {"status": status, "structured_output": answer, "usage": {"input_tokens": 10, "output_tokens": 2}}}


class Llm(unittest.TestCase):
    def test_long_text_is_cut_at_line_ends_and_nothing_is_lost(self):
        text = "".join(f"주석 줄 {i}\n" for i in range(100)) + "가" * 500
        parts = llm.chunks(text, 200)
        self.assertEqual(text, "".join(parts))
        self.assertTrue(all(len(p.encode()) <= 200 for p in parts))

    def test_only_a_long_report_takes_several_turns(self):
        self.assertEqual(1, len(llm.messages("s", "q", "짧은 원문")))
        sent = llm.messages("s", "q", "줄\n" * 100_000)
        self.assertGreater(len(sent), 2)
        self.assertIn("\n\nq", sent[-1])

    def test_the_last_answer_is_taken(self):
        found, reply = llm.reply_of(stream(result({"facts": [1]}), result({"facts": [2]})), "facts", 2)
        self.assertEqual([2], found)
        self.assertEqual(10, reply["usage"]["input_tokens"])

    def test_a_reply_that_cannot_be_trusted_is_thrown_away(self):
        tool = {"event": "step_update", "step_update": {"tool_info": {"name": "search_web"}}}
        for output, turns in ((stream(tool, result({"facts": [1]})), 1), (stream(result({"facts": [1]})), 2),
                              (stream(result({"facts": [1]}), {"note": "<truncated 12 bytes>"}), 1), (stream(result({})), 1)):
            with self.assertRaises(RuntimeError):
                llm.reply_of(output, "facts", turns)

    def test_what_is_left_of_the_limits(self):
        agy = "Gemini Models\tWeekly Limit Remaining\t99%\tx\nGemini Models\tFive Hour Limit Remaining\t97%\tx\nClaude and GPT models\tFive Hour Limit Remaining\t100%\tx"
        self.assertEqual({"7d": 99, "5h": 97}, llm.agy_left(agy))
        claude = "Current session: 43% used · resets\nCurrent week (all models): 59% used · resets"
        self.assertEqual({"5h": 57, "7d": 41}, llm.claude_left(claude))
        lines = llm.describe({"agy": {"5h": 97, "7d": 99}}, {"agy": {"5h": 90, "7d": 99}})
        self.assertEqual("agy 5시간: 97% → 90% 남음 (7%p 사용)", lines[0])
        self.assertEqual("claude 5시간: 읽지 못함", lines[2])


if __name__ == "__main__":
    unittest.main()
