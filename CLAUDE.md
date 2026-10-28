# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 이 저장소는

Claude Code용 **스킬 모음**이다. 빌드·린트·테스트 체계는 없다. 스킬 하나는 `SKILL.md`(YAML frontmatter `name`, `description` + 본문 지침) 파일 하나이고, 필요하면 같은 폴더의 `scripts/`, `references/`에 보조 파일을 둔다. 대부분의 사용자는 한국어로 예배·찬양팀 관련 작업을 요청한다.

## 스킬의 두 종류와 위치

- **직접 만든 스킬**: `.claude/skills/<이름>/`에만 둔다. 예: `sheets-creator`
- **외부에서 설치한 스킬**: `npx skills add <owner/repo>`로 설치한다(`find-skills` 스킬 참고).
  - 설치하면 `.agents/skills/<이름>/`과 `.claude/skills/<이름>/`에 **같은 내용이 복사**되고, `skills-lock.json`에 출처와 해시가 기록된다.
  - 외부 스킬을 지울 때는 세 곳을 모두 정리한다: 두 폴더와 `skills-lock.json` 항목. 커밋 `2a01cd7`이 그 예다.
  - 외부 스킬 내용은 직접 고치지 않는다. 고치면 해시가 어긋나고 `npx skills update` 때 덮어쓰인다.

## 스킬 작성 관례 (기존 `sheets-creator` 기준)

- `description`에는 무엇을 하는지와 **언제 써야 하는지**를 함께 적는다. 사용자가 "스킬"이라고 말하지 않아도 이 스킬이 쓰이도록, 실제 요청 예시 문장까지 넣는다.
- 본문은 규칙만 나열하지 않고 **왜 그 규칙인지**를 함께 적는다. 예: "PDF는 텍스트 추출 대신 이미지로 본다. 가사가 음절 단위로 흩어져 순서가 섞이기 때문이다."
- 보조 스크립트는 의존성이 없어도 돌아가게 대체 경로를 둔다. 예: `pdftoppm`이 없으면 `pypdfium2`를 쓰고, 둘 다 없으면 설치 방법을 안내하는 메시지를 출력한다.
- 본문에서 스크립트는 `<이 스킬 폴더>/scripts/...`처럼 스킬 폴더 기준 상대 경로로 가리킨다.

## 스크립트 단독 실행

```bash
python .claude/skills/sheets-creator/scripts/pdf_to_images.py "<악보.pdf>" "<출력 폴더>" [배율, 기본 2.0]
```

## 기타

- `docs/`에는 사용자용 안내 문서(PDF)가 있다. 스킬 동작과는 관계없다.
