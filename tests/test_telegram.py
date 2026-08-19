from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import notice_checker as checker
import telegram_monitor as monitor
import telegram_sender as sender


def sample_notice(notice_id: str = "148900001") -> checker.Notice:
    return checker.Notice(
        source_id="korea_press_release",
        source_name="정책브리핑 보도자료",
        notice_id=notice_id,
        sequence="",
        title="전력시장 제도개선 보도자료",
        department="기후에너지환경부",
        author="정책브리핑",
        published_date="2026-08-18",
        url=f"https://www.korea.kr/example?newsId={notice_id}",
        has_attachment=False,
    )


class TelegramTests(unittest.TestCase):
    def test_recent_chats_are_deduplicated(self) -> None:
        response = {
            "ok": True,
            "result": [
                {
                    "update_id": 1,
                    "message": {
                        "chat": {
                            "id": 1234,
                            "type": "private",
                            "first_name": "순현",
                        }
                    },
                },
                {
                    "update_id": 2,
                    "message": {
                        "chat": {
                            "id": 1234,
                            "type": "private",
                            "first_name": "순현",
                        }
                    },
                },
            ],
        }
        with patch.object(sender, "telegram_request", return_value=response):
            chats = sender.get_recent_chats("123:token")
        self.assertEqual(1, len(chats))
        self.assertEqual("1234", chats[0]["chat_id"])

    def test_send_message_uses_chat_and_text(self) -> None:
        with patch.object(
            sender,
            "telegram_request",
            return_value={"ok": True, "result": {"message_id": 9}},
        ) as request:
            result = sender.send_message("123:token", "456", "시험")
        self.assertEqual(9, result["message_id"])
        payload = request.call_args.args[2]
        self.assertEqual("456", payload["chat_id"])
        self.assertEqual("시험", payload["text"])

    def test_notice_message_contains_required_fields(self) -> None:
        message = monitor.message_for_notice(sample_notice())
        self.assertIn("정책브리핑 보도자료", message)
        self.assertIn("전력시장 제도개선 보도자료", message)
        self.assertIn("2026-08-18", message)
        self.assertIn("https://www.korea.kr/example", message)

    def test_successful_notice_is_added_first(self) -> None:
        old = sample_notice("1")
        new = sample_notice("2")
        state = {"seen": {old.state_key: asdict(old)}}
        monitor.add_seen_notice(state, new, 5000)
        self.assertEqual(new.state_key, next(iter(state["seen"])))
        self.assertIn(old.state_key, state["seen"])

    def test_partial_failure_records_only_success(self) -> None:
        old = sample_notice("1")
        success = sample_notice("2")
        failure = sample_notice("3")
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_path = root / "config.json"
            state_path = root / "state.json"
            result_path = root / "result.json"
            checker.atomic_write_json(config_path, checker.DEFAULT_CONFIG)
            checker.atomic_write_json(
                state_path,
                {
                    "schema_version": 1,
                    "source_id": checker.COLLECTION_ID,
                    "source_name": checker.COLLECTION_NAME,
                    "source_url": checker.SOURCE_PUBLIC_URL,
                    "initialized_at": checker.now_iso(),
                    "last_acknowledged_at": checker.now_iso(),
                    "seen": {old.state_key: asdict(old)},
                },
            )
            args = type(
                "Args",
                (),
                {
                    "config": config_path,
                    "state": state_path,
                    "output": result_path,
                },
            )()
            with (
                patch.object(
                    checker,
                    "collect_notices",
                    return_value={
                        "notices": [old, success, failure],
                        "successful_source_ids": [old.source_id],
                        "errors": [],
                    },
                ),
                patch.object(
                    monitor,
                    "credentials_from_environment",
                    return_value=("123:token", "456"),
                ),
                patch.object(
                    monitor,
                    "send_message",
                    side_effect=[{}, RuntimeError("temporary error")],
                ),
            ):
                exit_code = monitor.command_run(args)
            self.assertEqual(2, exit_code)
            state = checker.load_json(state_path)
            self.assertIn(success.state_key, state["seen"])
            self.assertNotIn(failure.state_key, state["seen"])
            result = checker.load_json(result_path)
            self.assertEqual(1, result["sent_count"])
            self.assertEqual(1, result["failed_count"])

    def test_new_source_is_baselined_without_telegram(self) -> None:
        old = sample_notice("1")
        new_source = checker.Notice(
            source_id=checker.KPX_SOURCE_ID,
            source_name=checker.KPX_SOURCE_NAME,
            notice_id="77945",
            sequence="522",
            title="기존 전력거래소 공지",
            department="시장정산팀",
            author="시장정산팀",
            published_date="2026-08-18",
            url="https://www.kpx.or.kr/example",
            has_attachment=False,
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config_path = root / "config.json"
            state_path = root / "state.json"
            result_path = root / "result.json"
            checker.atomic_write_json(config_path, checker.DEFAULT_CONFIG)
            checker.atomic_write_json(
                state_path,
                {
                    "schema_version": 1,
                    "source_id": checker.COLLECTION_ID,
                    "source_name": checker.COLLECTION_NAME,
                    "source_url": checker.SOURCE_PUBLIC_URL,
                    "initialized_at": checker.now_iso(),
                    "last_acknowledged_at": checker.now_iso(),
                    "seen": {old.state_key: asdict(old)},
                },
            )
            args = type(
                "Args",
                (),
                {
                    "config": config_path,
                    "state": state_path,
                    "output": result_path,
                },
            )()
            with (
                patch.object(
                    checker,
                    "collect_notices",
                    return_value={
                        "notices": [old, new_source],
                        "successful_source_ids": [
                            old.source_id,
                            new_source.source_id,
                        ],
                        "errors": [],
                    },
                ),
                patch.object(
                    monitor,
                    "credentials_from_environment",
                    return_value=("123:token", "456"),
                ),
                patch.object(monitor, "send_message") as send,
            ):
                self.assertEqual(0, monitor.command_run(args))
            send.assert_not_called()
            state = checker.load_json(state_path)
            self.assertIn(new_source.state_key, state["seen"])
            self.assertIn(new_source.source_id, state["initialized_source_ids"])


if __name__ == "__main__":
    unittest.main()
