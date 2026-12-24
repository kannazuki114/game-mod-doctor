# Game Mod Doctor

[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | **한국어**

**Google Antigravity**([Agent Skills](https://agentskills.io/) 오픈 표준 호환)용 게임 모드 진단, 의존성 정렬, 가역적 트랜잭션 복구 및 오프라인 정적 악성코드 검사 스킬입니다. **Python 3.13+ 표준 라이브러리**만으로 구현되어 별도 외부 패키지가 필요 없습니다.

## 주요 기능

- **읽기 전용 증거 수집 및 의존성 진단 (`discover`, `scan`)**
  - 다중 Steam 라이브러리(교차 드라이브 창작마당 폴백 포함) 및 리디렉션된 Windows `문서(Documents)` 폴더를 자동 탐지합니다.
  - 다운로드 폴더, 실제 설치, 설정상 활성화, 런타임 로그 로딩 상태를 구분하여 선행 모드 누락, 비활성 의존성, 버전 불일치, 중복 ID, 순환 의존성 및 최초 치명 오류를 진단합니다.
- **트랜잭션 기반 가역 수정 및 롤백 (`plan`, `apply`, `history`, `restore`, `bisect`, `record`)**
  - 모든 설정 변경은 `plan` 미리보기 다이제스트 검증(`apply --confirm <digest>`), 실행 중인 게임/모드 매니저 프로세스 점검, 전후 파일 해시 검증을 거치며 `%LOCALAPPDATA%\GameModDoctor`에 복구 저널을 기록해 안전하게 되돌릴 수 있습니다.
  - 의존성을 유지한 이진 탐색 분리(`bisect`)와 회차별 버전·로그 비교(`record` / `history`)를 지원합니다.
- **오프라인 정적 악성코드·트로이목마 검사 (`audit`, `scan --audit`)**
  - 엄격한 읽기 전용: 검사 대상 파일을 절대 실행·임포트·자동 삭제하지 않으며 심볼릭 링크/정션을 건너뛰고 크기 제한 및 Zip Bomb 방어를 적용합니다.
  - 이중 확장자 위장, 미디어/데이터 파일 내부 숨김 `MZ`/`PE` 헤더, PE/.NET 어셈블리(ASCII/UTF-8 및 UTF-16LE `#US` 문자열 힙 동시 추출), `.zip` / `.jar`(`.class` 상수) / `.tmod`(내장 `.dll`) 중첩 아카이브, Lua/Shell 스크립트 및 Noita 샌드박스 해제 플래그를 정적 분석합니다.
  - 위험 등급(`critical` / `high` / `medium` / `info`)별 마스킹된 증거, SHA-256 및 VirusTotal 해시 조회 URL을 제공합니다(로컬 파일은 절대 업로드하지 않습니다).
- **비파괴 독립 호환 패치 생성 (`--patch`, `export-patch`)**
  - 원본 게임이나 기존 모드를 수정하지 않고 Barotrauma 아이템 XML 스칼라 병합 패치와 Stardew Valley Content Patcher 2.x 독립 팩을 생성합니다.

## 지원 게임

### 전용 어댑터 (15종)

| 게임 | AppID | 모드 | 핵심 지원 내용 |
| --- | --- | --- | --- |
| **Barotrauma** | `602960` | 읽기 + 가역 쓰기 | `config_player.xml` 일반 패키지 정렬, 활성/비활성, 아이템 XML 패치 |
| **Kenshi** | `233860` | 읽기 + 가역 쓰기 | `data/mods.cfg` 정렬 및 활성/비활성 |
| **Slay the Spire 2** | `2868840` | 읽기 + 가역 쓰기 | Steam 계정별 `settings.save`, 마스터 스위치, 의존성 및 Godot 로그 점검 |
| **Stardew Valley** | `413150` | 읽기 + 가역 토글 | SMAPI `manifest.json`, 점(`.`) 접두사 토글(Vortex 관리 폴더 보호), Content Patcher 내보내기 |
| **tModLoader** | `1281930` | 읽기 + 가역 토글 | 순수 표준 라이브러리 `.tmod` 바이너리 `Info` 의존성 파싱, 다중 버전 창작마당 선택, `enabled.json` |
| **Slay the Spire** | `646570` | 읽기 + 가역 쓰기 | ModTheSpire `mod_lists.json` 프로필, `.jar` `ModTheSpire.json` 의존성 매핑 |
| **Project Zomboid** | `108600` | 읽기 + 가역 쓰기 | Build 41/42 `mod.info` 변형 지원, `default.txt` 및 세이브 `mods.txt`의 `mods { ... }` 블록 무손실 수정 |
| **The Binding of Isaac: Rebirth** | `250900` | 읽기 + 가역 토글 | `metadata.xml`, Repentance 계열 `options.ini`의 `EnableMods` 점검, `disable.it` 트랜잭션 토글 |
| **Noita** | `881100` | 읽기 + 가역 쓰기 | `mod.xml` / `mod_id.txt` / `compatibility.xml`, 슬롯별 `mod_config.xml` 정렬 및 토글 |
| **Darkest Dungeon** | `262060` | 읽기 전용 진단 | `project.xml`, 에셋 중복 점검, 바이너리 세이브 보호 |
| **Elin** | `2135150` | 읽기 전용 진단 | `package.xml` `loadPriority`, `loadorder.txt`, BepInEx 및 Unity 로그 |
| **Don't Starve Together** | `322330` | 읽기 전용 진단 | `modinfo.lua` 정적 구문 파싱, `Master`/`Caves` `modoverrides.lua` 샤드 불일치 점검 |
| **Stellaris** | `281990` | 읽기 전용 진단 | `dlc_load.json` 및 `.mod` 유령 경로(누락 파일) 탐지, 하단 덮어쓰기 순서, `replace_path` 충돌 |
| **VPet Simulator** | `1920960` | 읽기 전용 진단 | `info.lps` 및 `Setting.lps`(`onmod` / `passmod`), 미승인 코드 DLL 경고 |
| **Probably Stolen** | `4348910` | 읽기 전용 진단 | 네이티브 Unity `manifest.xml`, `<Prerequisites>`, `<Assemblies>` DLL/충돌 검사, `<Capabilities>` 권한 및 `[ModLoader]`/`[ModSteamGuard]` 로그 |

### 강화된 범용 모드 (`generic`)
- 그 외 모든 Steam 또는 수동 설치 게임에 대해 `BepInEx`(`doorstop_config.ini` 경유 창작마당 버전 포함), `MelonLoader`, `info.ini`, `manifest.json`, `mod.xml`, `workshop.json` 및 일반 로그를 읽기 전용으로 분석합니다.

## 설치 방법 (Google Antigravity)

### 전역 스킬 (권장)

```powershell
git clone https://github.com/kannazuki114/game-mod-doctor.git "$env:USERPROFILE\.gemini\config\skills\game-mod-doctor"
```

다음 턴부터 `~/.gemini/config/skills/game-mod-doctor/SKILL.md`가 자동으로 인식됩니다(Antigravity App / CLI / IDE 모두 지원). 자연어로 요청하거나 `/game-mod-doctor`로 직접 호출할 수 있습니다.

### 워크스페이스 스킬
특정 저장소에서만 사용하려면 `<workspace-root>/.agents/skills/game-mod-doctor/` 경로에 배치하세요.

## 빠른 시작 (Windows PowerShell)

**Windows** 및 **Python 3.13+**(`py -3`) 환경이 필요합니다. 스킬 폴더에 `__pycache__`가 생성되지 않도록 항상 `-B` 옵션을 함께 사용하세요.

```powershell
$doctor = Join-Path $env:USERPROFILE '.gemini\config\skills\game-mod-doctor\scripts\doctor.py'

# 1. 설치된 Steam 게임 목록 탐색
py -3 -B $doctor discover

# 2. 읽기 전용 스캔 (의존성, 로드 순서, 최신 로그 진단)
py -3 -B $doctor scan --game 'tmodloader'

# 3. 오프라인 정적 악성코드 검사 (설치된 게임 / 설치 전 압축 파일)
py -3 -B $doctor audit --game 'sts'
py -3 -B $doctor audit --path 'D:\Downloads\new-mod.zip'

# 4. 가역 수정 미리보기·적용 및 트랜잭션 이력 조회
$preview = py -3 -B $doctor plan --game 'kenshi' --before 'Base.mod' 'Patch.mod' | ConvertFrom-Json
if ($LASTEXITCODE -eq 0) {
    py -3 -B $doctor apply --game 'kenshi' --before 'Base.mod' 'Patch.mod' --confirm $preview.digest
}
py -3 -B $doctor history --game 'kenshi'
```

## 프로젝트 구조

```text
game-mod-doctor/
├── SKILL.md                  # Antigravity 메인 스킬 매니페스트 및 워크플로
├── references/
│   ├── diagnosis.md          # 진단 증거, 로그 분석 및 로컬 규칙 안내
│   ├── repair.md             # 가역 수정, 복구 및 이진 탐색 안내
│   ├── security.md           # 정적 악성코드 검사, 해시 조회 및 리버싱 연계 안내
│   └── games/                # 15종 게임별 전용 레퍼런스
└── scripts/
    ├── doctor.py             # CLI 진입점 (UTF-8 JSON 출력)
    ├── discovery.py          # 다중 Steam 라이브러리 및 Windows 폴더 탐색
    ├── diagnostics.py        # 의존성, 버전, 중복 및 에셋 충돌 검사
    ├── load_order.py         # 결정적 위상 정렬 및 이진 탐색 클로저
    ├── logs.py               # 크기 제한·민감정보 마스킹 로그 분석기
    ├── security.py           # 오프라인 다중 포맷 정적 보안 감사 엔진
    ├── recovery.py           # 해시 검증 트랜잭션 적용 및 롤백 엔진
    ├── patches.py            # 독립 XML / Content Patcher 패치 생성기
    ├── knowledge.py          # 버전 범위 로컬 규칙 및 이력 저장소
    ├── models.py             # 공통 데이터 계약
    └── adapters/             # 15종 게임 전용 어댑터 + 범용 폴백
```

## 안전 및 개인정보 보호 원칙

- **기본 읽기 전용**: `discover`, `scan`, `audit`는 게임 설정이나 세이브 파일을 수정하지 않습니다.
- **무단 변경 차단**: `apply`는 최신 `plan` 다이제스트, 게임/매니저 미실행 확인 및 파일 지문 검증을 모두 통과해야만 쓰기를 수행합니다.
- **완전 오프라인**: 정적 보안 검사 시 로컬 파일, 로그 또는 Steam ID를 외부 서비스로 전송하지 않습니다.
