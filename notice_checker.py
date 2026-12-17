#!/usr/bin/env python3
"""에너지·환경 관련 기관 공지 수집·신규 판정 프로그램.

Python 표준 라이브러리만 사용한다. GitHub Actions에서 Telegram 발송기를
연결할 수 있도록 수집(scan)과 확인 완료(acknowledge)를 분리한다.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import html
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = APP_DIR / "config.json"
DEFAULT_STATE_PATH = APP_DIR / "notice_state.json"
DEFAULT_RESULT_PATH = APP_DIR / "latest_check.json"

COLLECTION_ID = "mcee_monitor"
COLLECTION_NAME = "에너지·환경 기관 통합 모니터링"
SOURCE_ID = "mcee_notice"
SOURCE_NAME = "기후에너지환경부 공지·공고"
SOURCE_HOME = "https://www.mcee.go.kr"
SOURCE_LIST_URL = f"{SOURCE_HOME}/home/web/board/list.do"
SOURCE_PUBLIC_URL = f"{SOURCE_HOME}/home/web/index.do?menuId=10524"
KOREA_HOME = "https://www.korea.kr"
TARGET_MINISTRY = "기후에너지환경부"
TARGET_MINISTRY_CODE = "A00019"
KOREA_SOURCES = (
    {
        "source_id": "korea_policy_news",
        "source_name": "정책브리핑 정책뉴스",
        "list_path": "/news/policyNewsList.do",
        "detail_path": "/news/policyNewsView.do",
    },
    {
        "source_id": "korea_press_release",
        "source_name": "정책브리핑 보도자료",
        "list_path": "/briefing/pressReleaseList.do",
        "detail_path": "/briefing/pressReleaseView.do",
    },
    {
        "source_id": "korea_fact_check",
        "source_name": "정책브리핑 사실은 이렇습니다",
        "list_path": "/briefing/actuallyList.do",
        "detail_path": "/briefing/actuallyView.do",
    },
)
KPX_SOURCE_ID = "kpx_notice"
KPX_SOURCE_NAME = "전력거래소 공지사항"
KPX_HOME = "https://www.kpx.or.kr"
KPX_LIST_URL = f"{KPX_HOME}/board.es?mid=a11201000000&bid=0042"

KEPCO_SOURCE_ID = "kepco_notice"
KEPCO_SOURCE_NAME = "한국전력 공지사항"
KEPCO_HOME = "https://www.kepco.co.kr"
KEPCO_LIST_URL = f"{KEPCO_HOME}/home/media/newsroom/notice/boardList.do"

KEA_SOURCE_ID = "kea_notice"
KEA_SOURCE_NAME = "한국에너지공단 공지사항"
KEA_HOME = "https://www.energy.or.kr"
KEA_LIST_URL = f"{KEA_HOME}/front/board/List2.do"

KNREC_SOURCE_ID = "knrec_notice"
KNREC_SOURCE_NAME = "한국에너지공단 재생에너지센터 공지사항"
KNREC_HOME = "https://www.knrec.or.kr"
KNREC_LIST_URL = f"{KNREC_HOME}/biz/pds/notice/list.do"
KNREC_VIEW_URL = f"{KNREC_HOME}/biz/pds/notice/view.do"
KNREC_TITLE_PREFIX = "재생에너지센터 | 자료실 | 알림/뉴스 | 공지사항 |"
KNREC_MAX_TITLE_LOOKUPS = 10

ALL_SOURCE_IDS = (
    SOURCE_ID,
    *(source["source_id"] for source in KOREA_SOURCES),
    KPX_SOURCE_ID,
    KEPCO_SOURCE_ID,
    KEA_SOURCE_ID,
    KNREC_SOURCE_ID,
)
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 Chrome/151 Safari/537.36 "
    "Energy-Agency-GitHub-Notice-Checker/1.3"
)

DEFAULT_CONFIG: dict[str, Any] = {
    "monitor": {
        "pages": 1,
        "items_per_page": 50,
        "korea_pages": 2,
        "request_timeout_seconds": 25,
        "retries": 3,
        "max_seen": 5000,
        "ca_bundle": "",
    }
}


@dataclass(frozen=True)
class Notice:
    source_id: str
    source_name: str
    notice_id: str
    sequence: str
    title: str
    department: str
    author: str
    published_date: str
    url: str
    has_attachment: bool

    @property
    def state_key(self) -> str:
        return f"{self.source_id}:{self.notice_id}"

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Notice":
        required = {
            "source_id",
            "source_name",
            "notice_id",
            "sequence",
            "title",
            "department",
            "author",
            "published_date",
            "url",
            "has_attachment",
        }
        missing = required.difference(value)
        if missing:
            raise RuntimeError(
                "공지 결과에 필수 항목이 없습니다: " + ", ".join(sorted(missing))
            )
        return cls(
            source_id=str(value["source_id"]),
            source_name=str(value["source_name"]),
            notice_id=str(value["notice_id"]),
            sequence=str(value["sequence"]),
            title=str(value["title"]),
            department=str(value["department"]),
            author=str(value["author"]),
            published_date=str(value["published_date"]),
            url=str(value["url"]),
            has_attachment=bool(value["has_attachment"]),
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def normalize_text(value: str) -> str:
    value = html.unescape(value).replace("\xa0", " ")
    return re.sub(r"\s+", " ", value).strip()


class MceeNoticeParser(HTMLParser):
    """기후부 공지 목록의 table_case01 테이블을 읽는다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.table_depth = 0
        self.in_target_table = False
        self.in_row = False
        self.in_cell = False
        self.current_cells: list[str] = []
        self.current_cell_parts: list[str] = []
        self.current_href = ""
        self.current_title = ""
        self.current_has_attachment = False
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attrs_dict = {key: (value or "") for key, value in attrs}

        if tag == "table":
            if self.in_target_table:
                self.table_depth += 1
            elif "table_case01" in attrs_dict.get("class", "").split():
                self.in_target_table = True
                self.table_depth = 1
            return

        if not self.in_target_table:
            return

        if tag == "tr":
            self.in_row = True
            self.current_cells = []
            self.current_href = ""
            self.current_title = ""
            self.current_has_attachment = False
        elif tag == "td" and self.in_row:
            self.in_cell = True
            self.current_cell_parts = []
        elif tag == "a" and self.in_row:
            href = html.unescape(attrs_dict.get("href", ""))
            if "/home/web/board/read.do" in href and "boardId=" in href:
                self.current_href = href
                self.current_title = normalize_text(attrs_dict.get("title", ""))
        elif tag == "img" and self.in_row:
            alt = normalize_text(attrs_dict.get("alt", ""))
            if "첨부" in alt and "파일" in alt:
                self.current_has_attachment = True

    def handle_endtag(self, tag: str) -> None:
        if not self.in_target_table:
            return

        if tag == "td" and self.in_cell:
            self.current_cells.append(
                normalize_text(" ".join(self.current_cell_parts))
            )
            self.current_cell_parts = []
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False
        elif tag == "table":
            self.table_depth -= 1
            if self.table_depth <= 0:
                self.in_target_table = False
                self.table_depth = 0

    def handle_data(self, data: str) -> None:
        if self.in_target_table and self.in_row and self.in_cell:
            self.current_cell_parts.append(data)

    def _finish_row(self) -> None:
        if not self.current_href:
            return

        board_ids = parse_qs(urlsplit(self.current_href).query).get("boardId", [])
        if not board_ids or not board_ids[0].isdigit():
            return
        if len(self.current_cells) < 5:
            return

        notice_id = board_ids[0]
        title = self.current_title or self.current_cells[1]
        if not title:
            return

        canonical_url = (
            f"{SOURCE_HOME}/home/web/board/read.do?"
            + urlencode(
                {
                    "menuId": "10524",
                    "boardId": notice_id,
                    "boardMasterId": "39",
                }
            )
        )
        self.notices.append(
            Notice(
                source_id=SOURCE_ID,
                source_name=SOURCE_NAME,
                notice_id=notice_id,
                sequence=self.current_cells[0] or "공지",
                title=title,
                department=self.current_cells[2],
                author=self.current_cells[3],
                published_date=self.current_cells[4],
                url=canonical_url,
                has_attachment=self.current_has_attachment,
            )
        )


def parse_mcee_notices(page_html: str) -> list[Notice]:
    parser = MceeNoticeParser()
    parser.feed(page_html)
    return parser.notices


class KoreaBriefingParser(HTMLParser):
    """정책브리핑 목록의 상세 링크·제목·날짜·발행기관을 읽는다."""

    def __init__(self, source: dict[str, str]) -> None:
        super().__init__(convert_charrefs=True)
        self.source = source
        self.li_depth = 0
        self.current_href = ""
        self.current_id = ""
        self.in_strong = False
        self.title_parts: list[str] = []
        self.source_depth = 0
        self.source_span_depth = 0
        self.current_source_parts: list[str] = []
        self.source_values: list[str] = []
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attrs_dict = {key: (value or "") for key, value in attrs}
        if tag == "li":
            if self.li_depth == 0:
                self.current_href = ""
                self.current_id = ""
                self.title_parts = []
                self.source_values = []
            self.li_depth += 1
            return
        if self.li_depth <= 0:
            return
        if tag == "a" and not self.current_href:
            href = html.unescape(attrs_dict.get("href", ""))
            if self.source["detail_path"] in href:
                ids = parse_qs(urlsplit(href).query).get("newsId", [])
                if ids and ids[0].isdigit():
                    self.current_href = href
                    self.current_id = ids[0]
        elif tag == "strong" and self.current_href:
            self.in_strong = True
        elif tag == "span":
            classes = attrs_dict.get("class", "").split()
            if "source" in classes:
                self.source_depth = 1
            elif self.source_depth > 0:
                self.source_depth += 1
                self.source_span_depth += 1
                self.current_source_parts = []

    def handle_endtag(self, tag: str) -> None:
        if self.li_depth <= 0:
            return
        if tag == "strong" and self.in_strong:
            self.in_strong = False
        elif tag == "span" and self.source_depth > 0:
            if self.source_span_depth > 0:
                value = normalize_text(" ".join(self.current_source_parts))
                if value:
                    self.source_values.append(value)
                self.current_source_parts = []
                self.source_span_depth -= 1
            self.source_depth -= 1
        elif tag == "li":
            self.li_depth -= 1
            if self.li_depth == 0:
                self._finish_item()

    def handle_data(self, data: str) -> None:
        if self.li_depth <= 0:
            return
        if self.in_strong:
            self.title_parts.append(data)
        if self.source_depth > 0 and self.source_span_depth > 0:
            self.current_source_parts.append(data)

    def _finish_item(self) -> None:
        if not self.current_id or not self.current_href:
            return
        title = normalize_text(" ".join(self.title_parts))
        date = next(
            (
                value
                for value in self.source_values
                if re.fullmatch(r"\d{4}[.-]\d{2}[.-]\d{2}", value)
            ),
            "",
        )
        agency = next(
            (
                value
                for value in reversed(self.source_values)
                if value == TARGET_MINISTRY
            ),
            "",
        )
        if not title or not date or agency != TARGET_MINISTRY:
            return
        self.notices.append(
            Notice(
                source_id=self.source["source_id"],
                source_name=self.source["source_name"],
                notice_id=self.current_id,
                sequence="",
                title=title,
                department=agency,
                author="정책브리핑",
                published_date=date.replace(".", "-"),
                url=(
                    f"{KOREA_HOME}{self.source['detail_path']}?"
                    f"newsId={self.current_id}"
                ),
                has_attachment=False,
            )
        )


def parse_korea_notices(page_html: str, source: dict[str, str]) -> list[Notice]:
    parser = KoreaBriefingParser(source)
    parser.feed(page_html)
    unique: dict[str, Notice] = {}
    for notice in parser.notices:
        unique.setdefault(notice.notice_id, notice)
    return list(unique.values())


class KpxNoticeParser(HTMLParser):
    """전력거래소 공지사항 표를 읽는다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.table_depth = 0
        self.in_table = False
        self.in_row = False
        self.in_cell = False
        self.cells: list[str] = []
        self.cell_parts: list[str] = []
        self.href = ""
        self.has_attachment = False
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {key: (value or "") for key, value in attrs}
        if tag == "table":
            if self.in_table:
                self.table_depth += 1
            elif "tstyle_list" in values.get("class", "").split():
                self.in_table = True
                self.table_depth = 1
            return
        if not self.in_table:
            return
        if tag == "tr":
            self.in_row = True
            self.cells = []
            self.href = ""
            self.has_attachment = False
        elif tag == "td" and self.in_row:
            self.in_cell = True
            self.cell_parts = []
        elif tag == "a" and self.in_row:
            href = html.unescape(values.get("href", ""))
            if "list_no=" in href and "act=view" in href:
                self.href = href
        elif tag == "img" and self.in_row:
            self.has_attachment = True

    def handle_endtag(self, tag: str) -> None:
        if not self.in_table:
            return
        if tag == "td" and self.in_cell:
            self.cells.append(normalize_text(" ".join(self.cell_parts)))
            self.cell_parts = []
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False
        elif tag == "table":
            self.table_depth -= 1
            if self.table_depth <= 0:
                self.in_table = False
                self.table_depth = 0

    def handle_data(self, data: str) -> None:
        if self.in_table and self.in_row and self.in_cell:
            self.cell_parts.append(data)

    def _finish_row(self) -> None:
        ids = parse_qs(urlsplit(self.href).query).get("list_no", [])
        if not ids or not ids[0].isdigit() or len(self.cells) < 4:
            return
        title = re.sub(r"^새글\s*", "", self.cells[1]).strip()
        if not title:
            return
        self.notices.append(
            Notice(
                source_id=KPX_SOURCE_ID,
                source_name=KPX_SOURCE_NAME,
                notice_id=ids[0],
                sequence=self.cells[0],
                title=title,
                department=self.cells[2],
                author=self.cells[2],
                published_date=self.cells[3].replace("/", "-"),
                url=urljoin(KPX_HOME, self.href),
                has_attachment=self.has_attachment,
            )
        )


def parse_kpx_notices(page_html: str) -> list[Notice]:
    parser = KpxNoticeParser()
    parser.feed(page_html)
    return parser.notices


class KepcoNoticeParser(HTMLParser):
    """한국전력 공지사항 카드 목록을 읽는다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.card_depth = 0
        self.badge_depth = 0
        self.title_depth = 0
        self.badge_parts: list[str] = []
        self.badges: list[str] = []
        self.title_parts: list[str] = []
        self.notice_id = ""
        self.has_attachment = False
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {key: (value or "") for key, value in attrs}
        classes = values.get("class", "").split()
        if tag == "div":
            if self.card_depth:
                self.card_depth += 1
            elif "card" in classes and "board" in classes:
                self.card_depth = 1
                self.badges = []
                self.title_parts = []
                self.notice_id = ""
                self.has_attachment = "has-file-item" in classes
            return
        if not self.card_depth:
            return
        if tag == "span" and "badge" in classes:
            self.badge_depth = 1
            self.badge_parts = []
        elif self.badge_depth and tag == "span":
            self.badge_depth += 1
        elif tag == "a" and "title" in classes:
            onclick = html.unescape(values.get("href", ""))
            match = re.search(
                r"fn_Detail\(\s*['\"]14['\"]\s*,\s*['\"](\d+)['\"]\s*\)",
                onclick,
            )
            if match:
                self.notice_id = match.group(1)
                self.title_depth = 1
        elif self.title_depth:
            self.title_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if not self.card_depth:
            return
        if self.title_depth:
            self.title_depth -= 1
        if self.badge_depth:
            if tag == "span":
                self.badge_depth -= 1
                if self.badge_depth == 0:
                    value = normalize_text(" ".join(self.badge_parts))
                    if value:
                        self.badges.append(value)
                    self.badge_parts = []
        if tag == "div":
            self.card_depth -= 1
            if self.card_depth == 0:
                self._finish_card()

    def handle_data(self, data: str) -> None:
        if self.badge_depth:
            self.badge_parts.append(data)
        if self.title_depth:
            self.title_parts.append(data)

    def _finish_card(self) -> None:
        title = normalize_text(" ".join(self.title_parts))
        if not self.notice_id or not title or len(self.badges) < 3:
            return
        sequence = self.badges[0].removeprefix("No.")
        category = self.badges[1]
        published_date = self.badges[2].replace(".", "-")
        self.notices.append(
            Notice(
                source_id=KEPCO_SOURCE_ID,
                source_name=KEPCO_SOURCE_NAME,
                notice_id=self.notice_id,
                sequence=sequence,
                title=title,
                department=category,
                author="한국전력공사",
                published_date=published_date,
                url=(
                    f"{KEPCO_HOME}/home/media/newsroom/notice/boardView.do?"
                    + urlencode({"boardMngNo": "14", "boardNo": self.notice_id})
                ),
                has_attachment=self.has_attachment,
            )
        )


def parse_kepco_notices(page_html: str) -> list[Notice]:
    parser = KepcoNoticeParser()
    parser.feed(page_html)
    return parser.notices


class KeaNoticeParser(HTMLParser):
    """한국에너지공단 공지사항 표를 읽는다."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.table_depth = 0
        self.in_table = False
        self.in_row = False
        self.in_cell = False
        self.cells: list[str] = []
        self.cell_parts: list[str] = []
        self.notice_id = ""
        self.has_attachment = False
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {key: (value or "") for key, value in attrs}
        if tag == "table":
            if self.in_table:
                self.table_depth += 1
            else:
                self.in_table = True
                self.table_depth = 1
            return
        if not self.in_table:
            return
        if tag == "tr":
            self.in_row = True
            self.cells = []
            self.notice_id = ""
            self.has_attachment = False
        elif tag == "td" and self.in_row:
            self.in_cell = True
            self.cell_parts = []
        elif tag == "a" and self.in_row:
            onclick = html.unescape(values.get("onclick", ""))
            match = re.search(
                r"fn_Detail\(\s*['\"]2['\"]\s*,\s*['\"](\d+)['\"]\s*\)",
                onclick,
            )
            if match:
                self.notice_id = match.group(1)
        elif self.in_row and tag == "p":
            if "tb_file" in values.get("class", "").split():
                self.has_attachment = True

    def handle_endtag(self, tag: str) -> None:
        if not self.in_table:
            return
        if tag == "td" and self.in_cell:
            self.cells.append(normalize_text(" ".join(self.cell_parts)))
            self.cell_parts = []
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False
        elif tag == "table":
            self.table_depth -= 1
            if self.table_depth <= 0:
                self.in_table = False
                self.table_depth = 0

    def handle_data(self, data: str) -> None:
        if self.in_table and self.in_row and self.in_cell:
            self.cell_parts.append(data)

    def _finish_row(self) -> None:
        if not self.notice_id or len(self.cells) < 4:
            return
        title = self.cells[1]
        if not title:
            return
        self.notices.append(
            Notice(
                source_id=KEA_SOURCE_ID,
                source_name=KEA_SOURCE_NAME,
                notice_id=self.notice_id,
                sequence=self.cells[0].replace(",", ""),
                title=title,
                department="",
                author="한국에너지공단",
                published_date=self.cells[3],
                url=(
                    f"{KEA_HOME}/front/board/View2.do?"
                    + urlencode({"boardMngNo": "2", "boardNo": self.notice_id})
                ),
                has_attachment=self.has_attachment,
            )
        )


def parse_kea_notices(page_html: str) -> list[Notice]:
    parser = KeaNoticeParser()
    parser.feed(page_html)
    return parser.notices


class KnrecNoticeParser(HTMLParser):
    """재생에너지센터 공지사항 표를 읽는다.

    열 구성: 번호(또는 '공지') | 진행여부 | 분류 | 제목 | 담당부서 | 등록일 |
    첨부파일 | 조회수. 같은 페이지의 메일 구독 신청 표에는 view.do 링크가
    없으므로 상세 링크가 있는 행만 공지로 인정한다.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_row = False
        self.in_cell = False
        self.cells: list[str] = []
        self.cell_parts: list[str] = []
        self.notice_id = ""
        self.has_attachment = False
        self.notices: list[Notice] = []

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = {key: (value or "") for key, value in attrs}
        if tag == "tr":
            self.in_row = True
            self.cells = []
            self.notice_id = ""
            self.has_attachment = False
        elif tag == "td" and self.in_row:
            self.in_cell = True
            self.cell_parts = []
        elif tag == "a" and self.in_row:
            href = html.unescape(values.get("href", ""))
            if "view.do" in href and not self.notice_id:
                ids = parse_qs(urlsplit(href).query).get("no", [])
                if ids and ids[0].isdigit():
                    self.notice_id = ids[0]
            if "file_down(" in values.get("onclick", ""):
                self.has_attachment = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self.in_cell:
            self.cells.append(normalize_text(" ".join(self.cell_parts)))
            self.cell_parts = []
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            self._finish_row()
            self.in_row = False

    def handle_data(self, data: str) -> None:
        if self.in_row and self.in_cell:
            self.cell_parts.append(data)

    def _finish_row(self) -> None:
        if not self.notice_id or len(self.cells) < 6:
            return
        title = self.cells[3]
        published_date = self.cells[5].replace(".", "-")
        if not title or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_date):
            return
        self.notices.append(
            Notice(
                source_id=KNREC_SOURCE_ID,
                source_name=KNREC_SOURCE_NAME,
                notice_id=self.notice_id,
                sequence=self.cells[0] or "공지",
                title=title,
                department=self.cells[4],
                author="한국에너지공단 재생에너지센터",
                published_date=published_date,
                url=f"{KNREC_VIEW_URL}?" + urlencode({"no": self.notice_id}),
                has_attachment=self.has_attachment,
            )
        )


def parse_knrec_notices(page_html: str) -> list[Notice]:
    parser = KnrecNoticeParser()
    parser.feed(page_html)
    unique: dict[str, Notice] = {}
    for notice in parser.notices:
        unique.setdefault(notice.notice_id, notice)
    return list(unique.values())


def is_truncated_title(title: str) -> bool:
    return title.endswith("...") or title.endswith("…")


def parse_knrec_detail_title(page_html: str) -> str:
    """상세 페이지 <title>에서 전체 제목을 꺼낸다. 실패 시 빈 문자열."""
    match = re.search(r"<title>(.*?)</title>", page_html, re.S | re.I)
    if not match:
        return ""
    value = normalize_text(match.group(1))
    if not value.startswith(KNREC_TITLE_PREFIX):
        return ""
    return value[len(KNREC_TITLE_PREFIX):].strip()


def make_ssl_context(ca_bundle: str = "") -> Any:
    import ssl

    if ca_bundle.strip():
        return ssl.create_default_context(cafile=ca_bundle.strip())
    return ssl.create_default_context()


def decode_response_body(response: Any, body: bytes) -> str:
    try:
        charset = response.headers.get_content_charset() or ""
    except Exception:
        charset = ""
    for encoding in (charset, "utf-8", "euc-kr"):
        if not encoding:
            continue
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            pass
    return body.decode("utf-8", errors="replace")


def fetch_text(
    url: str,
    *,
    timeout_seconds: int,
    retries: int,
    ssl_context: Any,
    form_data: dict[str, str] | None = None,
) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        encoded_data = urlencode(form_data).encode("utf-8") if form_data else None
        request = Request(
            url,
            data=encoded_data,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": (
                    "text/html,application/xhtml+xml,"
                    "application/xml;q=0.9,*/*;q=0.8"
                ),
                "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.7",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urlopen(
                request, timeout=timeout_seconds, context=ssl_context
            ) as response:
                body = response.read()
                if not body:
                    raise RuntimeError("응답 본문이 비어 있습니다.")
                return decode_response_body(response, body)
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
            last_error = exc
            print(
                f"공지 목록 요청 실패 ({attempt}/{retries}): {exc}",
                file=sys.stderr,
            )
            if attempt < retries:
                time.sleep(min(2 ** (attempt - 1), 5))
    raise RuntimeError(f"공지 목록을 가져오지 못했습니다: {last_error}")


def fetch_mcee_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    pages = max(1, min(int(monitor_config.get("pages", 1)), 10))
    items_per_page = max(
        10, min(int(monitor_config.get("items_per_page", 50)), 50)
    )
    timeout_seconds = max(
        5, int(monitor_config.get("request_timeout_seconds", 25))
    )
    retries = max(1, min(int(monitor_config.get("retries", 3)), 5))
    ssl_context = make_ssl_context(str(monitor_config.get("ca_bundle", "")))

    notices_by_id: dict[str, Notice] = {}
    for page_index in range(pages):
        params = {
            "boardMasterId": "39",
            "menuId": "10524",
            "maxPageItems": str(items_per_page),
            "maxIndexPages": "10",
            "initialLoad": "selectValue",
            "pagerOffset": str(page_index * items_per_page),
            "searchKey": "",
            "searchValue": "",
        }
        page_url = f"{SOURCE_LIST_URL}?{urlencode(params)}"
        page_html = fetch_text(
            page_url,
            timeout_seconds=timeout_seconds,
            retries=retries,
            ssl_context=ssl_context,
        )
        parsed = parse_mcee_notices(page_html)
        if not parsed:
            raise RuntimeError(
                "기후부 공지 목록을 해석하지 못했습니다. "
                "홈페이지 구조 변경 가능성이 있습니다."
            )
        for notice in parsed:
            notices_by_id.setdefault(notice.notice_id, notice)

    notices = list(notices_by_id.values())
    if not notices:
        raise RuntimeError("수집된 공지가 0건입니다.")
    return notices


def fetch_korea_source_notices(
    monitor_config: dict[str, Any], source: dict[str, str]
) -> list[Notice]:
    pages = max(1, min(int(monitor_config.get("korea_pages", 2)), 10))
    timeout_seconds = max(
        5, int(monitor_config.get("request_timeout_seconds", 25))
    )
    retries = max(1, min(int(monitor_config.get("retries", 3)), 5))
    ssl_context = make_ssl_context(str(monitor_config.get("ca_bundle", "")))
    collected: dict[str, Notice] = {}
    for page_index in range(1, pages + 1):
        form_data = {
            "pageIndex": str(page_index),
            "repCodeType": "정부부처",
            "repCode": TARGET_MINISTRY_CODE,
            "startDate": "",
            "endDate": "",
            "srchWord": "",
            "period": "",
            "cateId": "",
        }
        page_html = fetch_text(
            urljoin(KOREA_HOME, source["list_path"]),
            timeout_seconds=timeout_seconds,
            retries=retries,
            ssl_context=ssl_context,
            form_data=form_data,
        )
        parsed = parse_korea_notices(page_html, source)
        if not parsed:
            raise RuntimeError(
                f"{source['source_name']} 목록을 해석하지 못했습니다. "
                "홈페이지 구조 또는 부처 코드 변경 가능성이 있습니다."
            )
        for notice in parsed:
            collected.setdefault(notice.state_key, notice)
    if not collected:
        raise RuntimeError(f"{source['source_name']} 수집 결과가 0건입니다.")
    return list(collected.values())


def fetch_korea_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    notices: list[Notice] = []
    for source in KOREA_SOURCES:
        notices.extend(fetch_korea_source_notices(monitor_config, source))
    return notices


def fetch_institution_page(
    monitor_config: dict[str, Any],
    url: str,
    parser: Any,
    source_name: str,
) -> list[Notice]:
    timeout_seconds = max(
        5, int(monitor_config.get("request_timeout_seconds", 25))
    )
    retries = max(1, min(int(monitor_config.get("retries", 3)), 5))
    ssl_context = make_ssl_context(str(monitor_config.get("ca_bundle", "")))
    page_html = fetch_text(
        url,
        timeout_seconds=timeout_seconds,
        retries=retries,
        ssl_context=ssl_context,
    )
    notices = parser(page_html)
    if not notices:
        raise RuntimeError(
            f"{source_name} 목록을 해석하지 못했습니다. "
            "홈페이지 구조 변경 가능성이 있습니다."
        )
    return notices


def fetch_kpx_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    return fetch_institution_page(
        monitor_config, KPX_LIST_URL, parse_kpx_notices, KPX_SOURCE_NAME
    )


def fetch_kepco_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    return fetch_institution_page(
        monitor_config, KEPCO_LIST_URL, parse_kepco_notices, KEPCO_SOURCE_NAME
    )


def fetch_kea_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    return fetch_institution_page(
        monitor_config, KEA_LIST_URL, parse_kea_notices, KEA_SOURCE_NAME
    )


def fetch_knrec_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    """목록 1페이지(상단 고정 공지 + 최신 일반 공지 10건)를 수집한다.

    목록에서 '...'으로 잘린 제목은 상세 페이지 제목으로 보완하며, 보완에
    실패해도 수집 자체는 실패로 처리하지 않는다.
    """
    notices = fetch_institution_page(
        monitor_config, KNREC_LIST_URL, parse_knrec_notices, KNREC_SOURCE_NAME
    )
    timeout_seconds = max(
        5, int(monitor_config.get("request_timeout_seconds", 25))
    )
    ssl_context = make_ssl_context(str(monitor_config.get("ca_bundle", "")))
    completed: list[Notice] = []
    lookups = 0
    for notice in notices:
        if is_truncated_title(notice.title) and lookups < KNREC_MAX_TITLE_LOOKUPS:
            lookups += 1
            try:
                full_title = parse_knrec_detail_title(
                    fetch_text(
                        notice.url,
                        timeout_seconds=timeout_seconds,
                        retries=1,
                        ssl_context=ssl_context,
                    )
                )
                if full_title:
                    notice = replace(notice, title=full_title)
            except Exception as exc:
                print(
                    f"재생에너지센터 전체 제목 확인 실패(목록 제목 사용): "
                    f"{notice.notice_id}: {exc}",
                    file=sys.stderr,
                )
        completed.append(notice)
    return completed


def collect_notices(monitor_config: dict[str, Any]) -> dict[str, Any]:
    """출처별로 수집한다. 한 출처의 실패가 다른 출처를 막지 않는다."""
    collectors: list[tuple[str, str, Any]] = [
        (SOURCE_ID, SOURCE_NAME, fetch_mcee_notices),
        *[
            (
                source["source_id"],
                source["source_name"],
                lambda config, item=source: fetch_korea_source_notices(
                    config, item
                ),
            )
            for source in KOREA_SOURCES
        ],
        (KPX_SOURCE_ID, KPX_SOURCE_NAME, fetch_kpx_notices),
        (KEPCO_SOURCE_ID, KEPCO_SOURCE_NAME, fetch_kepco_notices),
        (KEA_SOURCE_ID, KEA_SOURCE_NAME, fetch_kea_notices),
        (KNREC_SOURCE_ID, KNREC_SOURCE_NAME, fetch_knrec_notices),
    ]
    unique: dict[str, Notice] = {}
    successful_source_ids: list[str] = []
    errors: list[dict[str, str]] = []
    for source_id, source_name, collector in collectors:
        try:
            source_notices = collector(monitor_config)
            if not source_notices:
                raise RuntimeError("수집 결과가 0건입니다.")
            for notice in source_notices:
                unique.setdefault(notice.state_key, notice)
            successful_source_ids.append(source_id)
            print(f"수집 성공: {source_name} {len(source_notices)}건")
        except Exception as exc:
            errors.append(
                {
                    "source_id": source_id,
                    "source_name": source_name,
                    "error": str(exc),
                }
            )
            print(f"수집 실패(계속 진행): {source_name}: {exc}", file=sys.stderr)
    if not successful_source_ids or not unique:
        details = "; ".join(
            f"{item['source_name']}: {item['error']}" for item in errors
        )
        raise RuntimeError(f"모든 출처 수집에 실패했습니다. {details}")
    return {
        "notices": list(unique.values()),
        "successful_source_ids": successful_source_ids,
        "errors": errors,
    }


def fetch_all_notices(monitor_config: dict[str, Any]) -> list[Notice]:
    return collect_notices(monitor_config)["notices"]


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as temporary_file:
            json.dump(data, temporary_file, ensure_ascii=False, indent=2)
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def load_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as file:
            value = json.load(file)
    except FileNotFoundError as exc:
        raise RuntimeError(f"파일이 없습니다: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"JSON 형식 오류({path.name}): {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"{path.name}의 최상위 값은 객체여야 합니다.")
    return value


def load_config(path: Path) -> dict[str, Any]:
    if path.exists():
        custom = load_json(path)
    else:
        custom = {}
    monitor = dict(DEFAULT_CONFIG["monitor"])
    custom_monitor = custom.get("monitor", {})
    if not isinstance(custom_monitor, dict):
        raise RuntimeError("config.json의 monitor 값은 객체여야 합니다.")
    monitor.update(custom_monitor)
    return {"monitor": monitor}


def load_initialized_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise RuntimeError(
            "기준선이 없습니다. 먼저 'python notice_checker.py initialize'를 "
            "실행하세요."
        )
    state = load_json(path)
    if state.get("source_id") != COLLECTION_ID or not state.get("initialized_at"):
        raise RuntimeError("상태 파일이 현재 통합 수집기의 기준선이 아닙니다.")
    if not isinstance(state.get("seen"), dict):
        raise RuntimeError("상태 파일의 seen 값은 객체여야 합니다.")
    return state


def notice_map(notices: list[Notice]) -> dict[str, dict[str, Any]]:
    return {notice.state_key: asdict(notice) for notice in notices}


def make_result(mode: str, notices: list[Notice]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "mode": mode,
        "checked_at": now_iso(),
        "source_id": COLLECTION_ID,
        "source_name": COLLECTION_NAME,
        "source_url": SOURCE_PUBLIC_URL,
        "notice_count": len(notices),
        "notices": [asdict(notice) for notice in notices],
    }


def find_new_notices(
    notices: list[Notice], state: dict[str, Any]
) -> list[Notice]:
    seen = state["seen"]
    return [notice for notice in notices if notice.state_key not in seen]


def initialized_source_ids(state: dict[str, Any]) -> set[str]:
    stored = state.get("initialized_source_ids")
    if isinstance(stored, list):
        return {str(value) for value in stored if str(value)}
    derived: set[str] = set()
    for key, value in state.get("seen", {}).items():
        if isinstance(value, dict) and value.get("source_id"):
            derived.add(str(value["source_id"]))
        elif ":" in str(key):
            derived.add(str(key).split(":", 1)[0])
    return derived


def add_notices_to_seen(
    state: dict[str, Any], notices: list[Notice], max_seen: int
) -> None:
    merged: dict[str, Any] = {}
    for notice in notices:
        merged[notice.state_key] = asdict(notice)
    for key, value in state["seen"].items():
        if key not in merged:
            merged[key] = value
        if len(merged) >= max_seen:
            break
    state["seen"] = merged


def print_notices(notices: list[Notice], limit: int) -> None:
    for notice in notices[:limit]:
        attachment = " [첨부]" if notice.has_attachment else ""
        print(
            f"{notice.published_date} | {notice.source_name} | "
            f"{notice.title}{attachment} | ID {notice.notice_id}"
        )
        print(f"  {notice.url}")
    if len(notices) > limit:
        print(f"... 외 {len(notices) - limit}건")


def command_check(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    collection = collect_notices(config["monitor"])
    notices = collection["notices"]
    print(f"수집 성공: {COLLECTION_NAME} {len(notices)}건")
    if collection["errors"]:
        print(f"일부 출처 실패: {len(collection['errors'])}개", file=sys.stderr)
    print_notices(notices, args.limit)
    if args.output:
        result = make_result("check", notices)
        result["source_errors"] = collection["errors"]
        atomic_write_json(args.output, result)
        print(f"전체 수집 결과 저장: {args.output}")
    return 0


def command_initialize(args: argparse.Namespace) -> int:
    if args.state.exists() and not args.force:
        raise RuntimeError(
            f"상태 파일이 이미 있습니다: {args.state}. 다시 만들려면 --force를 "
            "사용하세요."
        )
    config = load_config(args.config)
    collection = collect_notices(config["monitor"])
    notices = collection["notices"]
    initialized_at = now_iso()
    state = {
        "schema_version": 1,
        "source_id": COLLECTION_ID,
        "source_name": COLLECTION_NAME,
        "source_url": SOURCE_PUBLIC_URL,
        "initialized_at": initialized_at,
        "last_acknowledged_at": initialized_at,
        "initialized_source_ids": collection["successful_source_ids"],
        "last_source_errors": collection["errors"],
        "seen": notice_map(notices),
    }
    atomic_write_json(args.state, state)
    result = make_result("initialize", [])
    result["baseline_count"] = len(notices)
    result["initialized_source_ids"] = collection["successful_source_ids"]
    result["source_errors"] = collection["errors"]
    atomic_write_json(args.output, result)
    print(f"기준선 생성 완료: 현재 공지 {len(notices)}건")
    print(f"상태 파일: {args.state}")
    return 0


def command_scan(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = load_initialized_state(args.state)
    collection = collect_notices(config["monitor"])
    notices = collection["notices"]
    new_notices = find_new_notices(notices, state)
    result = make_result("scan", new_notices)
    result["current_notice_count"] = len(notices)
    result["new_notice_count"] = len(new_notices)
    result["source_errors"] = collection["errors"]
    result["state_updated"] = False
    atomic_write_json(args.output, result)

    if new_notices:
        print(f"신규 공지 발견: {len(new_notices)}건")
        print_notices(new_notices, len(new_notices))
    else:
        print(f"신규 공지 없음: 현재 목록 {len(notices)}건 확인")
    print("상태 파일은 변경하지 않았습니다.")
    print(f"검사 결과: {args.output}")
    return 0


def command_acknowledge(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    state = load_initialized_state(args.state)
    result = load_json(args.result)
    if result.get("mode") != "scan" or result.get("source_id") != COLLECTION_ID:
        raise RuntimeError("현재 수집기의 scan 결과 파일이 아닙니다.")
    raw_notices = result.get("notices")
    if not isinstance(raw_notices, list):
        raise RuntimeError("검사 결과의 notices 값은 배열이어야 합니다.")
    acknowledged = [
        Notice.from_dict(value)
        for value in raw_notices
        if isinstance(value, dict)
    ]
    if len(acknowledged) != len(raw_notices):
        raise RuntimeError("검사 결과에 올바르지 않은 공지 값이 있습니다.")

    max_seen = max(100, int(config["monitor"].get("max_seen", 5000)))
    merged: dict[str, Any] = {}
    for notice in acknowledged:
        merged[notice.state_key] = asdict(notice)
    for key, value in state["seen"].items():
        if key not in merged:
            merged[key] = value
        if len(merged) >= max_seen:
            break

    state["seen"] = merged
    state["last_acknowledged_at"] = now_iso()
    state["last_acknowledged_check"] = result.get("checked_at", "")
    atomic_write_json(args.state, state)
    print(f"확인 완료 처리: 신규 공지 {len(acknowledged)}건")
    print(f"상태 파일: {args.state}")
    return 0


def add_common_paths(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG_PATH, help="설정 JSON 경로"
    )
    parser.add_argument(
        "--state", type=Path, default=DEFAULT_STATE_PATH, help="상태 JSON 경로"
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="에너지·환경 기관 통합 자료 수집 및 신규 판정"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check", help="현재 공지를 수집해 화면에 표시(상태 변경 없음)"
    )
    add_common_paths(check_parser)
    check_parser.add_argument("--limit", type=int, default=20)
    check_parser.add_argument(
        "--output", type=Path, help="전체 수집 결과를 저장할 선택 JSON 경로"
    )
    check_parser.set_defaults(handler=command_check)

    initialize_parser = subparsers.add_parser(
        "initialize", help="현재 공지를 최초 기준선으로 저장"
    )
    add_common_paths(initialize_parser)
    initialize_parser.add_argument(
        "--output", type=Path, default=DEFAULT_RESULT_PATH
    )
    initialize_parser.add_argument(
        "--force", action="store_true", help="기존 기준선을 덮어씀"
    )
    initialize_parser.set_defaults(handler=command_initialize)

    scan_parser = subparsers.add_parser(
        "scan", help="기준선과 비교해 신규 공지를 JSON으로 저장"
    )
    add_common_paths(scan_parser)
    scan_parser.add_argument("--output", type=Path, default=DEFAULT_RESULT_PATH)
    scan_parser.set_defaults(handler=command_scan)

    acknowledge_parser = subparsers.add_parser(
        "acknowledge", help="scan 결과의 신규 공지를 확인 완료 처리"
    )
    add_common_paths(acknowledge_parser)
    acknowledge_parser.add_argument(
        "--result", type=Path, default=DEFAULT_RESULT_PATH
    )
    acknowledge_parser.set_defaults(handler=command_acknowledge)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    args.config = args.config.resolve()
    args.state = args.state.resolve()
    if hasattr(args, "output") and args.output:
        args.output = args.output.resolve()
    if hasattr(args, "result"):
        args.result = args.result.resolve()
    if hasattr(args, "limit"):
        args.limit = max(1, min(args.limit, 200))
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
