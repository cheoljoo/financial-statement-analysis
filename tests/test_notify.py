import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify


class NotifyTests(unittest.TestCase):
    def test_result_names(self):
        self.assertEqual(notify.result_of(0, "끝"), "성공")
        self.assertEqual(notify.result_of(124, ""), "시간 초과")
        self.assertEqual(notify.result_of(2, ""), "실패 (exit 2)")
        self.assertEqual(notify.result_of(0, "이전 실행 중이라 건너뜀"), "건너뜀")

    def test_only_mail_keys_are_read_from_the_env_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("GMAIL_SENDER=a@example.com\nGMAIL_APP_PASSWORD='ab cd'\nOTHER_SECRET=x\n")
            with mock.patch.dict(notify.os.environ, {"MAIL_ENV_FILE": str(path)}, clear=True):
                self.assertEqual(notify.settings(), {"GMAIL_SENDER": "a@example.com", "GMAIL_APP_PASSWORD": "ab cd"})

    def test_mail_has_summary_system_and_log(self):
        log = "2026-12-01 새 보고서: A, B\nTraceback (most recent call last):\n"
        with mock.patch.object(notify, "DB", Path("/nonexistent")):
            mail = notify.message(1, 60, log, {"GMAIL_SENDER": "a@example.com"})
        self.assertEqual(mail["To"], "a@example.com")
        self.assertIn("실패", mail["Subject"])
        body = mail.get_body(preferencelist=("plain",)).get_content()
        for text in ("회사 2곳", "Traceback", "IP 주소"):
            self.assertIn(text, body)
        self.assertEqual([p.get_filename() for p in mail.iter_attachments()], ["run.log"])

    def test_missing_password_is_reported(self):
        with self.assertRaises(OSError):
            notify.send(None, {})


if __name__ == "__main__":
    unittest.main()
