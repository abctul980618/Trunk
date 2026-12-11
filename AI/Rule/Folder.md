# 폴더 구조

```
Trunk/
├─ CLAUDE.md                 Claude Code가 자동으로 읽는 진입점 (AI/AGENTS.md를 불러옴)
└─ AI/
   ├─ AGENTS.md              AI 문서 목차
   ├─ Rule/                  규칙 (주제별 .md)
   ├─ Video/GIF.md           기능 문서 (AI/<Category>/<Feature>.md)
   └─ Tool/                  직접 만든 도구
      ├─ PlayHelper/         앱 본체 + 기능 코드 (PlayHelper/<Category>/<Feature>/)
      ├─ requirements.txt    패키지 목록 (하나로 모음)
      ├─ .venv/              가상환경 (하나를 같이 씀, Git에 올리지 않음)
      └─ output/<Category>/  결과물 (예: output/Video/, Git에 올리지 않음)
```

- 도구별 README는 만들지 않습니다. 사용법은 스크립트 맨 위 설명(docstring)과 `--help`에 적습니다.
- 결과물은 분류별로 `AI/Tool/output/<Category>/`에 저장합니다.
- 사용 언어: Python (`AI/Tool/.venv`)
