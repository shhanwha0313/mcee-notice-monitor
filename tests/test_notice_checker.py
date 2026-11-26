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

KPX_SAMPLE_HTML = """
<table class="tstyle_list"><tbody><tr>
<td>522</td><td><a href="/board.es?mid=a11201000000&amp;bid=0042&amp;act=view&amp;list_no=77945&amp;nPage=1"><span class="sr_only">새글</span> VPP 설명회 안내</a></td>
<td>시장정산팀</td><td>2026/08/18</td><td>154</td><td><img alt="pdf파일"></td>
</tr></tbody></table>
"""

KEPCO_SAMPLE_HTML = """
<div class="card board has-file-item col-4">
  <div><span class="badge gray">No.1,908</span><span class="badge blue">공모</span><span class="badge gray">2026.08.19</span></div>
  <a href="javascript:fn_Detail('14','2734');" class="title">KEPCO 글로벌 CSR 활동 수행기관 공모</a>
</div>
"""

KEA_SAMPLE_HTML = """
<table><tbody><tr class="cnt_txt">
<td>1,082</td><td><a onclick="javascript:fn_Detail('2','24621');"><span>산업진단 지원사업 공고</span></a></td>
<td><p class="tb_file"><span>첨부파일</span></p></td><td>2026-08-18</td><td>162</td>
</tr></tbody></table>
"""


KNREC_SAMPLE_HTML = """
<table><caption>메일 구독 신청</caption><tbody>
<tr><th>이메일</th><td colspan="3"><input type="text" id="EMAIL"></td></tr>
<tr><th>소속</th><td colspan="3"><span>민간</span></td></tr>
</tbody></table>
<table>
<caption>공지사항 리스트 관련된 표로 번호, 진행여부, 분류, 제목, 담당부서, 등록일, 첨부파일, 조회수로 구성되어있다.</caption>
<thead><tr><th>번호</th><th>진행여부</th><th>분류</th><th>제목</th><th>담당부서</th><th>등록일</th><th>첨부파일</th><th>조회수</th></tr></thead>
<tbody>
<tr> <td><span class="table_noti_txt" style="text-align:center">공지</span><!-- <font color="red"><b>[공지]</b></font> --></td>
<td><a href="./view.do?no=7303">진행</a></td> <td>[안내]</td>
<td class="left"> <a href="./view.do?no=7303">
 2026년 하반기 육상풍력 고정가격계약 경쟁입찰 종합설명회 안내 </a> </td>
<td> <a href="./view.do?no=7303"> RPS사업처 </a> </td> <td> 2026-11-25 </td>
<td> <a href="javascript:;" class="ico_hwp" onclick="file_down('7303','1','notice')"><span>한글파일</span></a> </td>
<td> 401 </td> </tr>
<tr> <td><span class="table_noti_txt" style="text-align:center">공지</span></td>
<td><a href="./view.do?no=6864">진행</a></td> <td>[안내]</td>
<td class="left"> <a href="./view.do?no=6864"> 신에너지 및 재생에너지 개발ㆍ이용ㆍ보급 촉진법 시행령 개정(예정)에 따른 공공건축물 재생에... </a> </td>
<td> <a href="./view.do?no=6864"> 재생지원사업처 </a> </td> <td> 2026-08-05 </td> <td> </td> <td> 13169 </td> </tr>
<tr> <td>499</td> <td><a href="./view.do?no=7223">종료</a></td>
<td style="text-align:center">[안내]</td>
<td style="text-align:left"><a href="./view.do?no=7223"> 태양광 수용성 관련 2차 설문조사 안내 </a></td>
<td><a href="./view.do?no=7223">태양광기획처</a></td> <td> 2026-10-19 </td> <td> </td> <td> 3299 </td> </tr>
</tbody></table>
"""

KNREC_DETAIL_HTML = """
<html><head><title>재생에너지센터 | 자료실 | 알림/뉴스 | 공지사항 | 신에너지 및 재생에너지 개발ㆍ이용ㆍ보급 촉진법 시행령 개정(예정)에 따른 공공건축물 재생에너지 설치의무화 제도 관련 안내(연료전지 제외)</title></head><body></body></html>
"""


class NoticeCheckerTests(unittest.TestCase):
    def test_parse_knrec_notice(self) -> None:
        notices = checker.parse_knrec_notices(KNREC_SAMPLE_HTML)
        self.assertEqual(["7303", "6864", "7223"], [n.notice_id for n in notices])
        first = notices[0]
        self.assertEqual(checker.KNREC_SOURCE_ID, first.source_id)
        self.assertEqual("공지", first.sequence)
        self.assertEqual(
            "2026년 하반기 육상풍력 고정가격계약 경쟁입찰 종합설명회 안내",
            first.title,
        )
        self.assertEqual("RPS사업처", first.department)
        self.assertEqual("2026-11-25", first.published_date)
        self.assertEqual(
            "https://www.knrec.or.kr/biz/pds/notice/view.do?no=7303", first.url
        )
        self.assertTrue(first.has_attachment)
        regular = notices[2]
        self.assertEqual("499", regular.sequence)
        self.assertEqual("태양광기획처", regular.department)
        self.assertFalse(regular.has_attachment)
        self.assertTrue(checker.is_truncated_title(notices[1].title))
        self.assertFalse(checker.is_truncated_title(first.title))

    def test_parse_knrec_detail_title(self) -> None:
        self.assertEqual(
            "신에너지 및 재생에너지 개발ㆍ이용ㆍ보급 촉진법 시행령 개정(예정)에 "
            "따른 공공건축물 재생에너지 설치의무화 제도 관련 안내(연료전지 제외)",
            checker.parse_knrec_detail_title(KNREC_DETAIL_HTML),
        )
        self.assertEqual(
            "", checker.parse_knrec_detail_title("<title>다른 페이지</title>")
        )

    def test_knrec_registered_as_source(self) -> None:
        self.assertIn(checker.KNREC_SOURCE_ID, checker.ALL_SOURCE_IDS)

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

    def test_parse_kpx_notice(self) -> None:
        notices = checker.parse_kpx_notices(KPX_SAMPLE_HTML)
        self.assertEqual(1, len(notices))
        self.assertEqual("77945", notices[0].notice_id)
        self.assertEqual("VPP 설명회 안내", notices[0].title)
        self.assertEqual("2026-08-18", notices[0].published_date)
        self.assertTrue(notices[0].has_attachment)

    def test_parse_kepco_notice(self) -> None:
        notices = checker.parse_kepco_notices(KEPCO_SAMPLE_HTML)
        self.assertEqual(1, len(notices))
        self.assertEqual("2734", notices[0].notice_id)
        self.assertEqual("공모", notices[0].department)
        self.assertIn("boardNo=2734", notices[0].url)
        self.assertTrue(notices[0].has_attachment)

    def test_parse_kea_notice(self) -> None:
        notices = checker.parse_kea_notices(KEA_SAMPLE_HTML)
        self.assertEqual(1, len(notices))
        self.assertEqual("24621", notices[0].notice_id)
        self.assertEqual("산업진단 지원사업 공고", notices[0].title)
        self.assertIn("boardNo=24621", notices[0].url)
        self.assertTrue(notices[0].has_attachment)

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
