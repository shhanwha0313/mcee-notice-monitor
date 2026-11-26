# 에너지·환경 기관 Telegram 공지 모니터 v1.4

기후에너지환경부, 전력거래소, 한국전력, 한국에너지공단(재생에너지센터 포함)의 신규 자료를
GitHub Actions에서 정기 확인하고 Telegram 개인 대화로 전송합니다.

## 감시 대상

- 기후에너지환경부 홈페이지 `공지·공고`
- 정책브리핑 `정책뉴스` 중 발행기관이 기후에너지환경부인 자료
- 정책브리핑 `보도자료` 중 발행기관이 기후에너지환경부인 자료
- 정책브리핑 `사실은 이렇습니다` 중 발행기관이 기후에너지환경부인 자료
- 전력거래소 `공지사항`
- 한국전력 `공지사항`
- 한국에너지공단 `공지사항`
- 한국에너지공단 재생에너지센터 `공지사항` (https://www.knrec.or.kr/biz/pds/notice/list.do)

정책브리핑은 현재 부처 코드 `A00019`로 요청한 뒤, 각 게시물의 발행기관이
정확히 `기후에너지환경부`인지 다시 확인해 다른 부처 자료를 제외합니다.

## 프로그램 안전 원칙

- Bot Token은 프로그램과 상태파일에 저장하지 않음
- 최초 기준선의 기존 자료는 Telegram으로 보내지 않음
- Telegram 발송에 성공한 자료만 `notice_state.json`에 기록
- 발송 실패 자료는 기록하지 않고 다음 실행에서 재시도
- 한 출처가 일시적으로 실패해도 나머지 출처는 계속 수집·전송
- 실패한 출처는 상태에 신규 공지로 기록하지 않고 다음 실행에서 재시도
- 기존 상태파일에 없는 기관은 첫 실행 때 현재 목록만 기준선으로 자동 등록
- GitHub Actions의 중복 실행 방지

## 기존 v1.3 저장소를 업데이트하는 경우 (재생에너지센터 추가)

`notice_checker.py`와 `tests/test_notice_checker.py`, 이 README만 덮어쓴 뒤
`monitor`를 한 번 수동 실행합니다.

- 기존 7개 출처의 기록은 그대로 유지됩니다.
- 재생에너지센터의 현재 목록은 첫 실행에서 기준선으로만 저장되며 Telegram으로
  보내지 않습니다.
- 이후 새로 등록되는 재생에너지센터 공지만 Telegram으로 전송됩니다.
- 목록에서 `...`으로 잘린 긴 제목은 상세 페이지에서 전체 제목을 확인해 보냅니다.

`notice_state.json`을 삭제하거나 `initialize`를 다시 실행하지 마십시오.

## 기존 v1.2 저장소를 업데이트하는 경우

수정본 파일을 저장소에 덮어쓴 뒤 `monitor`를 한 번 수동 실행합니다.

- 기존 기후부 및 정책브리핑 기록은 그대로 유지됩니다.
- 새로 추가된 3개 기관의 현재 목록은 기준선으로만 저장됩니다.
- 기준선 생성 과정에서는 과거 공지를 Telegram으로 보내지 않습니다.
- 이후 각 기관에 새로 등록되는 공지만 Telegram으로 전송됩니다.

따라서 기존 `notice_state.json`을 삭제하거나 `initialize`를 다시 실행하지
마십시오.

## 1. Chat ID 확인과 PC 시험

먼저 Telegram에서 생성한 봇에게 `/start`와 `테스트` 메시지를 보냅니다.
압축을 푼 뒤 다음 파일을 실행합니다.

`4_Telegram_ChatID확인.bat`

프로그램이 Bot Token을 묻습니다. 입력 문자는 화면에 표시되지 않고 파일에도
저장되지 않습니다. 정상적으로 봇과 대화를 찾으면 다음 작업을 수행합니다.

- 봇 계정 확인
- 최근 대화의 Chat ID 표시
- 선택한 대화로 시험 메시지 발송

화면에 표시되는 Chat ID를 별도로 기록합니다.

## 2. GitHub 비공개 저장소 생성

GitHub에서 새 비공개 저장소를 만듭니다. 예시 이름:

`mcee-notice-monitor`

압축을 푼 폴더 안의 파일과 `.github` 폴더를 저장소 최상위에 업로드합니다.
GitHub에서 최종 구조가 다음과 같아야 합니다.

```text
.github/workflows/notice-monitor.yml
notice_checker.py
telegram_sender.py
telegram_monitor.py
config.json
tests/
```

## 3. GitHub Secrets 등록

저장소에서 다음 메뉴로 이동합니다.

`Settings → Secrets and variables → Actions → New repository secret`

두 개를 등록합니다.

| Secret 이름 | 입력값 |
|---|---|
| `TELEGRAM_BOT_TOKEN` | BotFather에서 발급받은 Bot Token |
| `TELEGRAM_CHAT_ID` | 1단계에서 확인한 Chat ID |

Bot Token을 일반 파일, 코드, 이슈 또는 커밋 메시지에 입력하면 안 됩니다.

## 4. GitHub Actions 연결 시험

저장소의 `Actions` 탭에서 `Energy agency notice monitor`를 선택합니다.

1. `Run workflow` 클릭
2. 실행 작업에서 `test` 선택
3. 다시 `Run workflow` 클릭
4. Telegram에서 연결 성공 시험 메시지 확인

이 작업은 공지 기준선이나 상태파일을 변경하지 않습니다.

## 5. 최초 기준선 생성

시험 메시지가 정상적으로 도착하면 같은 화면에서 다시 실행합니다.

1. `Run workflow` 클릭
2. 실행 작업에서 `initialize` 선택
3. 실행 완료 확인

현재 수집되는 모든 자료를 기존 자료로 등록하고 `notice_state.json`을 저장소에
자동 커밋합니다. 이 단계에서는 기존 자료를 Telegram으로 보내지 않습니다.

`notice_state.json`이 이미 존재하면 안전을 위해 초기화를 거부합니다.

## 6. 실제 모니터링 시험

다시 `Run workflow`에서 `monitor`를 선택합니다.

- 신규 자료가 없으면 발송 없이 종료
- 신규 자료가 있으면 항목별 Telegram 메시지 발송
- 성공한 자료만 상태파일에 추가하고 자동 커밋

## 7. 자동 실행 주기

워크플로는 매시 `07분`과 `37분`, 즉 약 30분 간격으로 자동 실행됩니다.
GitHub 예약 실행은 사용량에 따라 실제 시작 시각이 지연될 수 있습니다.

실행 주기를 변경하려면 `.github/workflows/notice-monitor.yml`의 다음 값을
수정합니다.

```yaml
cron: "7,37 * * * *"
```

## 파일 설명

- `notice_checker.py`: 7개 출처 수집·신규 판정·상태 관리
- `telegram_sender.py`: Chat ID 확인과 Telegram API 전송
- `telegram_monitor.py`: 신규 자료 전송 및 성공 건별 상태 갱신
- `.github/workflows/notice-monitor.yml`: 예약·수동 실행과 상태 자동 커밋
- `config.json`: 수집 범위·통신 설정
- `notice_state.json`: 최초 기준선 생성 후 GitHub에서 자동 생성
- `latest_check.json`: 최근 실행 결과, 저장소에는 커밋하지 않음

## 로컬 수집 시험

Telegram이나 GitHub와 관계없이 수집만 확인할 수 있습니다.

```bash
python notice_checker.py check
python -m unittest discover -s tests -v
```
