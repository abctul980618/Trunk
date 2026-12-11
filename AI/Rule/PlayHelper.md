# PlayHelper

기능을 모아 둔 데스크톱 앱. 화면은 웹(HTML)이고 Edge 앱 모드 창으로 열립니다.

## 파일 (`AI/Tool/PlayHelper/`)
- `PlayHelper.pyw` — 로컬 서버(127.0.0.1:47821, 내 컴퓨터에서만 접속) + 창 실행. 창을 닫으면 서버도 꺼짐
- `PlayHelper.html` — 화면 전체 (HTML/CSS/JS 한 파일)
- `PlayHelper.ico` — 아이콘
- `make_shortcut.ps1` — 바로가기 만들기 (Trunk 폴더 + 바탕화면 + 시작 메뉴). Trunk의 `PlayHelper.lnk`는 PC마다 경로가 달라 Git에 올리지 않음
- `<Category>/<Feature>/` — 기능 코드 (예: `Video/GIF/GIF.py`)

## 화면 디자인
- 무채색만 씁니다. 그라데이션, 여러 색 섞기는 하지 않습니다.
- 테마는 밝게/어둡게 두 가지, 사이드바 아래 아이콘으로 바꿉니다. 설정 화면은 두지 않습니다.
- 배치는 촘촘하게 하나만 씁니다.
- 메뉴 이름은 짧게 (예: `GIF`). 화면 제목 아래 설명 문구, 단계 번호는 넣지 않습니다.
- 글자로 안 써도 알 수 있는 버튼은 아이콘으로 둡니다.
- 색은 CSS 변수(`--accent` 등)만 써서 두 테마에서 모두 보이게 합니다.

## 새 기능 추가
1. 사이드바에 분류(`영상`, `개발 환경` 등)별 메뉴 버튼 + `<section class="page" id="page-이름">` 추가
2. 기능 코드는 `AI/Tool/PlayHelper/<Category>/<Feature>/`에 두고, 서버 처리가 필요하면 `PlayHelper.pyw`의 `POST_ROUTES`에 함수 추가
3. 결과물은 `AI/Tool/output/<Category>/`에 저장
4. 기능 문서 `AI/<Category>/<Feature>.md` 만들기 (FeatureDoc 규칙 참고)
