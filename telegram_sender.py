#!/usr/bin/env python3
"""Telegram Bot API 전송 및 Chat ID 확인 도구."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_ROOT = "https://api.telegram.org"
DEFAULT_TIMEOUT_SECONDS = 25


def telegram_request(
    token: str,
    method: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    token = token.strip()
    if not token or ":" not in token:
        raise RuntimeError("Telegram Bot Token 형식이 올바르지 않습니다.")
    data = urlencode(payload or {}).encode("utf-8")
    request = Request(
        f"{API_ROOT}/bot{token}/{method}",
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "MCEE-GitHub-Notice-Checker/1.2",
        },
    )
    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Telegram API HTTP 오류 {exc.code}: {detail[:300]}"
        ) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Telegram API 연결 실패: {exc}") from exc

    try:
        result = json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Telegram API 응답이 JSON 형식이 아닙니다.") from exc
    if not isinstance(result, dict) or not result.get("ok"):
        description = (
            result.get("description", "알 수 없는 오류")
            if isinstance(result, dict)
            else "알 수 없는 오류"
        )
        raise RuntimeError(f"Telegram API 오류: {description}")
    return result


def get_bot_info(token: str) -> dict[str, Any]:
    result = telegram_request(token, "getMe")
    value = result.get("result")
    if not isinstance(value, dict):
        raise RuntimeError("봇 정보를 확인하지 못했습니다.")
    return value


def get_recent_chats(token: str) -> list[dict[str, str]]:
    result = telegram_request(
        token,
        "getUpdates",
        {"limit": "100", "timeout": "0", "allowed_updates": '["message"]'},
    )
    updates = result.get("result")
    if not isinstance(updates, list):
        raise RuntimeError("Telegram 업데이트 목록이 올바르지 않습니다.")

    chats: dict[str, dict[str, str]] = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        message = update.get("message")
        if not isinstance(message, dict):
            continue
        chat = message.get("chat")
        if not isinstance(chat, dict) or "id" not in chat:
            continue
        chat_id = str(chat["id"])
        display_name = (
            str(chat.get("title") or "").strip()
            or " ".join(
                part
                for part in (
                    str(chat.get("first_name") or "").strip(),
                    str(chat.get("last_name") or "").strip(),
                )
                if part
            )
            or str(chat.get("username") or "").strip()
            or "이름 없음"
        )
        chats[chat_id] = {
            "chat_id": chat_id,
            "type": str(chat.get("type") or ""),
            "name": display_name,
            "username": str(chat.get("username") or ""),
        }
    return list(chats.values())


def send_message(
    token: str,
    chat_id: str,
    text: str,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    if not str(chat_id).strip():
        raise RuntimeError("Telegram Chat ID가 비어 있습니다.")
    if not text.strip():
        raise RuntimeError("보낼 메시지가 비어 있습니다.")
    result = telegram_request(
        token,
        "sendMessage",
        {
            "chat_id": str(chat_id).strip(),
            "text": text,
            "disable_web_page_preview": "true",
        },
        timeout_seconds=timeout_seconds,
    )
    value = result.get("result")
    return value if isinstance(value, dict) else {}


def credentials_from_environment() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    missing = []
    if not token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not chat_id:
        missing.append("TELEGRAM_CHAT_ID")
    if missing:
        raise RuntimeError("환경변수가 없습니다: " + ", ".join(missing))
    return token, chat_id


def command_setup(_: argparse.Namespace) -> int:
    print("Bot Token은 화면에 표시하거나 파일에 저장하지 않습니다.")
    token = getpass.getpass("BotFather에서 받은 Bot Token 입력: ").strip()
    bot = get_bot_info(token)
    print(f"봇 확인: @{bot.get('username', '')}")
    chats = get_recent_chats(token)
    if not chats:
        raise RuntimeError(
            "최근 대화를 찾지 못했습니다. Telegram에서 봇에게 /start와 "
            "테스트 메시지를 보낸 뒤 다시 실행하세요."
        )
    print("\n확인된 Telegram 대화:")
    for index, chat in enumerate(chats, start=1):
        username = f" (@{chat['username']})" if chat["username"] else ""
        print(
            f"  {index}. {chat['name']}{username} | "
            f"종류: {chat['type']} | Chat ID: {chat['chat_id']}"
        )
    if len(chats) == 1:
        selected = chats[0]
    else:
        raw = input("시험 메시지를 받을 번호 선택: ").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= len(chats):
            raise RuntimeError("선택 번호가 올바르지 않습니다.")
        selected = chats[int(raw) - 1]
    send_message(
        token,
        selected["chat_id"],
        "✅ 기후에너지환경부 공지 모니터링 시험 메시지입니다.",
    )
    print("\n시험 메시지 발송 성공")
    print(f"GitHub Secret TELEGRAM_CHAT_ID 값: {selected['chat_id']}")
    print("Bot Token은 GitHub Secret TELEGRAM_BOT_TOKEN에 등록하세요.")
    return 0


def command_test(_: argparse.Namespace) -> int:
    token, chat_id = credentials_from_environment()
    bot = get_bot_info(token)
    send_message(
        token,
        chat_id,
        "✅ GitHub Actions와 Telegram 연결 시험에 성공했습니다.",
    )
    print(f"Telegram 시험 발송 성공: @{bot.get('username', '')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Telegram 설정 및 시험 도구")
    subparsers = parser.add_subparsers(dest="command", required=True)
    setup = subparsers.add_parser("setup", help="Chat ID 확인 및 시험 메시지")
    setup.set_defaults(handler=command_setup)
    test = subparsers.add_parser("test", help="환경변수로 시험 메시지 발송")
    test.set_defaults(handler=command_test)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
