#!/usr/bin/env python3
"""신규 자료를 Telegram으로 보내고 성공 건만 상태에 기록한다."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
import sys
from typing import Any

import notice_checker as checker
from telegram_sender import credentials_from_environment, send_message


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = APP_DIR / "config.json"
DEFAULT_STATE_PATH = APP_DIR / "notice_state.json"
DEFAULT_RESULT_PATH = APP_DIR / "latest_check.json"


def message_for_notice(notice: checker.Notice) -> str:
    attachment = "\n첨부파일: 있음" if notice.has_attachment else ""
    return (
        f"📢 [{notice.source_name}]\n\n"
        f"{notice.title}\n\n"
        f"등록일: {notice.published_date}"
        f"{attachment}\n"
        f"원문: {notice.url}"
    )


def add_seen_notice(
    state: dict[str, Any], notice: checker.Notice, max_seen: int
) -> None:
    merged: dict[str, Any] = {notice.state_key: asdict(notice)}
    for key, value in state["seen"].items():
        if key not in merged:
            merged[key] = value
        if len(merged) >= max_seen:
            break
    state["seen"] = merged
    state["last_acknowledged_at"] = checker.now_iso()


def command_run(args: argparse.Namespace) -> int:
    config = checker.load_config(args.config)
    state = checker.load_initialized_state(args.state)
    token, chat_id = credentials_from_environment()
    collection = checker.collect_notices(config["monitor"])
    notices = collection["notices"]
    max_seen = max(100, int(config["monitor"].get("max_seen", 5000)))

    initialized_ids = checker.initialized_source_ids(state)
    successful_ids = set(collection["successful_source_ids"])
    baseline_ids = successful_ids.difference(initialized_ids)
    baseline_notices = [
        notice for notice in notices if notice.source_id in baseline_ids
    ]
    if baseline_ids:
        checker.add_notices_to_seen(state, baseline_notices, max_seen)
        state["initialized_source_ids"] = sorted(initialized_ids | baseline_ids)
        state["last_source_errors"] = collection["errors"]
        checker.atomic_write_json(args.state, state)
        print(
            "신규 출처 기준선 자동 생성: "
            + ", ".join(sorted(baseline_ids))
            + f" ({len(baseline_notices)}건, Telegram 미전송)"
        )

    new_notices = checker.find_new_notices(notices, state)
    new_notices.sort(
        key=lambda item: (
            item.published_date,
            item.source_name,
            item.notice_id,
        )
    )
    successes: list[checker.Notice] = []
    failures: list[dict[str, str]] = []

    for notice in new_notices:
        try:
            send_message(token, chat_id, message_for_notice(notice))
            successes.append(notice)
            add_seen_notice(state, notice, max_seen)
            state["last_acknowledged_check"] = checker.now_iso()
            checker.atomic_write_json(args.state, state)
            print(f"전송 성공: [{notice.source_name}] {notice.title}")
        except Exception as exc:
            failures.append(
                {
                    "state_key": notice.state_key,
                    "title": notice.title,
                    "error": str(exc),
                }
            )
            print(
                f"전송 실패: [{notice.source_name}] {notice.title}: {exc}",
                file=sys.stderr,
            )

    result = checker.make_result("telegram_run", new_notices)
    result.update(
        {
            "current_notice_count": len(notices),
            "new_notice_count": len(new_notices),
            "sent_count": len(successes),
            "failed_count": len(failures),
            "sent_state_keys": [notice.state_key for notice in successes],
            "failures": failures,
            "state_updated": bool(successes or baseline_ids),
            "baseline_source_ids": sorted(baseline_ids),
            "baseline_notice_count": len(baseline_notices),
            "source_errors": collection["errors"],
        }
    )
    checker.atomic_write_json(args.output, result)

    if not new_notices:
        print(f"신규 자료 없음: 현재 목록 {len(notices)}건 확인")
    else:
        print(
            f"처리 결과: 신규 {len(new_notices)}건, "
            f"성공 {len(successes)}건, 실패 {len(failures)}건"
        )
    if failures:
        print("실패 자료는 상태에 기록하지 않아 다음 실행에서 재시도합니다.")
        return 2
    if collection["errors"]:
        print(
            f"일부 출처 수집 실패: {len(collection['errors'])}개. "
            "나머지 출처는 정상 처리했습니다.",
            file=sys.stderr,
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="에너지·환경 기관 신규 자료 Telegram 전송"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    run = subparsers.add_parser("run", help="신규 자료 확인·전송·상태 갱신")
    run.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    run.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    run.add_argument("--output", type=Path, default=DEFAULT_RESULT_PATH)
    run.set_defaults(handler=command_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.config = args.config.resolve()
    args.state = args.state.resolve()
    args.output = args.output.resolve()
    try:
        return int(args.handler(args))
    except KeyboardInterrupt:
        print("사용자가 실행을 중단했습니다.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
