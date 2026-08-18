from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest


PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import notice_checker as checker


SAMPLE_HTML = """
<html><body>
<table class="table_case01">
  <thead><tr><th>번호</th><th>제목</th><th>부서</th><th>작성자</th><th>등록일</th></tr></thead>
  <tbody>
    <tr>
      <td>공지</td>
      <td><a title="고정 공지" href="/home/web/board/read.do?menuId=10524&amp;boardId=100&amp;boardMasterId=39">고정 공지</a></td>
      <td>전력산업정책과</td><td>담당자</td><td>2026-08-17</td>
    </tr>
    <tr>
      <td>123</td>
      <td><a title="신규 사업 공고" href="/home/web/board/read.do?menuId=10524&amp;boardId=200&amp;boardMasterId=39">신규 사업 공고</a></td>
      <td>열산업혁신과</td><td>담당자</td><td>2026-08-18</td>
      <td><img alt="첨부파일" src="file.png"></td>
    </tr>
  </tbody>
</table>
</body></html>
"""

KOREA_SAMPLE_HTML = """
<html><body><div class="list_type"><ul>
  <li><a href="/news/policyNewsView.do?newsId=148900001">
    <span class="text"><strong>기후부 정책뉴스 제목</strong>
    <span class="source"><span>2026.08.18</span><span>기후에너지환경부</span></span>
    </span></a></li>
  <li><a href="/news/policyNewsView.do?newsId=148900002">
    <span class="text"><strong>다른 부처 정책뉴스</strong>
    <span class="source"><span>2026.08.18</span><span>산업통상부</span></span>
    </span></a></li>
</ul></div></body></html>
"""


class NoticeCheckerTests(unittest.TestCase):
    def test_parse_notice_table(self) -> None:
        notices = checker.parse_mcee_notices(SAMPLE_HTML)
        self.assertEqual(2, len(notices))
        self.assertEqual("100", notices[0].notice_id)
        self.assertEqual("신규 사업 공고", notices[1].title)
        self.assertTrue(notices[1].has_attachment)
        self.assertIn("boardId=200", notices[1].url)

    def test_find_new_notice(self) -> None:
        notices = checker.parse_mcee_notices(SAMPLE_HTML)
        state = {
            "seen": {
                notices[0].state_key: checker.asdict(notices[0]),
            }
        }
        new_notices = checker.find_new_notices(notices, state)
        self.assertEqual(["200"], [notice.notice_id for notice in new_notices])

    def test_parse_korea_filters_exact_ministry(self) -> None:
        notices = checker.parse_korea_notices(
            KOREA_SAMPLE_HTML, checker.KOREA_SOURCES[0]
        )
        self.assertEqual(1, len(notices))
        self.assertEqual("148900001", notices[0].notice_id)
        self.assertEqual("기후부 정책뉴스 제목", notices[0].title)
        self.assertEqual("2026-08-18", notices[0].published_date)
        self.assertEqual("기후에너지환경부", notices[0].department)

    def test_acknowledge_adds_only_scan_result(self) -> None:
        notices = checker.parse_mcee_notices(SAMPLE_HTML)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_path = root / "notice_state.json"
            result_path = root / "latest_check.json"
            config_path = root / "config.json"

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
                    "seen": {
                        notices[0].state_key: checker.asdict(notices[0]),
                    },
                },
            )
            result = checker.make_result("scan", [notices[1]])
            result["new_notice_count"] = 1
            checker.atomic_write_json(result_path, result)

            args = type(
                "Args",
                (),
                {
                    "config": config_path,
                    "state": state_path,
                    "result": result_path,
                },
            )()
            self.assertEqual(0, checker.command_acknowledge(args))
            with state_path.open("r", encoding="utf-8") as file:
                state = json.load(file)
            self.assertIn(notices[0].state_key, state["seen"])
            self.assertIn(notices[1].state_key, state["seen"])

    def test_parser_ignores_unrelated_table(self) -> None:
        self.assertEqual([], checker.parse_mcee_notices("<table><tr><td>x</td></tr></table>"))


if __name__ == "__main__":
    unittest.main()
