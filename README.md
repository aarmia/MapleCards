# 🩺 MECULATOR - 장비 딸깍 진단서

[![CI](https://github.com/aarmia/MapleCards/actions/workflows/ci.yml/badge.svg)](https://github.com/aarmia/MapleCards/actions/workflows/ci.yml)

**MECULATOR**는 메이플스토리 유저의 아이템 상태를 정밀 분석하여, 어떤 부위를 우선적으로 강화하거나 교체해야 하는지 정해진 기준을 통해 점수로 환산하여 가이드를 제공하는 **Precision Diagnosis System**입니다.

---

## 🚀 핵심 기능 (Key Features)

### 1. 캐릭터 장비 정밀 스캔
* **닉네임 기반 조회**: 넥슨 오픈 API를 연동하여 캐릭터의 현재 착용 장비 정보를 실시간으로 불러옵니다.
* **즐겨찾기**: 진단서의 ★ 즐겨찾기 버튼으로 닉네임을 최대 10개까지 저장하고, 검색창 아래 목록에서 눌러 바로 다시 조회합니다. 닉네임은 그 브라우저(localStorage)에만 남고 서버에는 저장하지 않습니다.
* **저장 프리셋 조합 자동 선택**: 장비·하이퍼스탯·유니온·링크·어빌리티의 조회 가능한 저장 프리셋 조합을 비교합니다. 보스 방어율 380%를 가정한 스탯 비교 지수가 가장 높은 조합을 분석하며 실제 게임 설정은 변경하지 않습니다. 필수 스탯 누락, 특수 직업은 기존 장비 잠재 점수 기준으로 대체하고 안내합니다. 복수 부스탯 직업은 부스탯마다 따로 역산해 투영합니다. 상세 기준은 [프리셋 최적화](docs/preset-optimization.md)를 참고하세요.
* **주스탯 전환 반영**: 바이퍼 · 캐논마스터 · 캡틴은 스탯 응답의 STR과 DEX 중 높은 쪽을 주스탯으로 평가합니다(`app/data/classes.toml`의 `switchable`). 스탯 응답은 현재 장착 기준이라 다른 프리셋이 선택되면 그 프리셋의 스탯으로 판단할 수 있습니다.
* **캐릭터별 기준**: 잠재·에디셔널과 추가옵션 모두 캐릭터 스탯으로 계산한 효율을 씁니다. 추가옵션 급수는 고정 주스탯 1 = 1급이고, 공/마·올스탯%·부스탯은 잠재 환산과 같은 캐릭터 효율로 급수로 바꿉니다. 적용된 계수는 응답의 `profile.context`와 상세 모달의 줄별 근거에 보입니다.
* **잠재능력 유효 스탯% 환산**: 무기류를 제외한 잠재·에디셔널의 유효 줄을 주스탯% 기준으로 환산합니다. 일반적인 단일 주·부스탯 직업은 캐릭터 스탯으로 부스탯 효율을 계산하며, 그 외에는 기존 기준 비율을 사용합니다. 심볼·하이퍼스탯·유니온·활성 헥사 스탯의 % 미적용 주스탯을 분리하고, 추가옵션 올스탯%와 장비 잠재를 반영합니다. 공/마% 복원에는 윗잠재·에디셔널·신규 소울 잠재·기존 소울 옵션을 포함합니다. 현재 API 스탯을 기준으로 선택한 장비·저장 프리셋의 효과 차이를 반영합니다. 예비 특수 반지는 합산하지 않습니다. 세트 효과는 현재 장비의 세트 수·활성 단계를 API와 대조한 후 검증된 차이만 적용하며, 미등록 장비·불일치·단계 누락은 보정하지 않고 이유를 표시합니다([검증 범위](docs/set-effects.md)). 특수 직업과 복수 부스탯 등은 일부 미보정입니다.
* **정확도 범위**: 모든 직업에 현재 공통 환산 로직을 사용하되 기존 주스탯·특수 직업 분기는 유지합니다. 직업별 패시브·조건부 버프·하이퍼 스킬을 추가 조회하거나 별도 보정하지 않습니다. API 최종 스탯에 이미 포함된 효과는 그대로 사용하며 중복 가산하거나 임의 차감하지 않습니다. 효율과 점수는 비교용 추정치로, 실제 전투 효율 및 외부 환산 사이트와 차이가 있을 수 있습니다. 특히 제논·데몬어벤져 등 특수 직업에는 추가 오차가 있을 수 있습니다.

### 2. 다차원 점수 산출 로직 (Scoring System)
단순한 수치 합산이 아닌, 아이템의 레벨과 부위별 특성을 고려한 **상대 점수제**를 채택했습니다.
* **추가옵션(Add)**: 급수를 그 아이템 레벨의 환생의 불꽃 최대 조합 급수로 나눈 비율로 점수를 매깁니다(만점 110). 최대 조합은 `scoring.toml`의 `add_option.flame` 표에서 같은 캐릭터 효율로 고릅니다.
* **잠재능력(Pot)**: 윗잠재와 에디셔널을 구분하여, 캐릭터 주스탯 및 공격력/마력 효율을 계산하여 점수화합니다.
* **스타포스(Star)**: 22성 전후의 효율 차이와 아이템 레벨에 따른 가중치를 적용합니다.
* **무기 · 보조무기 · 엠블렘(WSE)**: 공격력/마력%, 보스 데미지, 방어율 무시 중심의 별도 공식으로 평가합니다.
* **특수 장비**: 훈장 · 뱃지 · 포켓 아이템 · 칭호는 아이템 고유 기준으로 평가합니다.

### 3. 점수 근거와 스펙업 추천
* **스펙업 추천**: 강화 행동을 100억 메소당 최종뎀 증가 순으로 추천합니다 (장비별 행동 지침은 이 탭이 맡습니다). 헥사 코어 강화도 같은 목록에 섞여, 장비 강화와 헥사 강화 가운데 어느 쪽이 메소당 효율이 높은지 볼 수 있습니다. 헥사 강화 비용은 솔 에르다 조각 수 × 조각 시세(기본 550만 메소, 카드에서 변경 가능)이고 솔 에르다는 비용에 넣지 않습니다.
* **헥사 강화 순서**: 솔 에르다 조각 100개당 최종뎀이 가장 많이 오르는 강화를 하나씩 골라, 그만큼 올린 상태에서 다음을 고른 순서를 보여줍니다(같은 코어가 뒤에 다시 나올 수 있습니다). 화면에는 다음 5개를 먼저 보여주고, '전체 보기' 탭에서 만렙까지의 순서와 누적 조각을 볼 수 있습니다. 그 아래 카드에서는 가진 조각을 넣어 코어마다 몇 레벨까지 올릴 수 있는지 볼 수 있습니다. 헥사 만렙 랭커의 연무장 기록에서 잰 스킬별 딜 비중에 스킬 설명의 레벨별 수치를 곱한 값이며, 스킬 순서 시뮬레이션은 아닙니다. 다른 스킬의 딜을 올리는 코어(복제 딜 · 최종 데미지 패시브 · 시한 버프)는 대상 스킬에 곱하는 배수로 계산합니다(`app/data/hexa.toml`의 `effect`). 스킬 문구의 "○○ 데미지 N%p 증가" 패시브는 데이터를 만들 때 자동으로 읽습니다. 오리진 · 어센트 스킬 코어와 솔 헤카테의 10 · 20 · 30레벨 추가 효과(방어율 무시 · 보스 데미지, `hexa.toml`의 `bonus`)는 캐릭터의 방어율 무시 · 데미지 · 보스 데미지로 계산합니다. 스탯 버프 코어(프리드의 가호 VI · 파이렛 플래그 VI의 공격력 · 보스 데미지 · 크리티컬 데미지 · AP 능력치 %)는 장비 옵션과 같은 환산으로 최종 데미지를 구해, 버프를 쓴 뒤 지속시간 동안의 딜 비중(연무장 스킬 사용 시각 실측, `tools/hexa/buff_window.py`)만큼 반영합니다. 연무장 기록이 충분한 직업만 지원합니다(현재 41개 직업. 직업별 헥사 만렙 기록 8개 이상이어야 하며, 히어로 · 바이퍼 · 캡틴 · 일리움 · 키네시스 · 레테는 기록이 모자라, 메카닉은 계산하지 못하는 코어가 있어 빠져 있습니다. 미지원 직업은 첫 화면에, 지원 직업은 헥사 탭의 안내 문구에 나옵니다). 강화 비용은 비공식 자료 기준입니다(`app/data/hexa.toml`의 주석). 본 화면의 '헥사 강화' 탭에 나옵니다.
* **점수 근거 공개**: 아이템 상세 모달에서 원본 옵션과 함께 인식된 옵션별 환산값·가중치(`scoring_basis`)를 확인할 수 있습니다. 점수에 반영되지 않은 옵션도 이유(다른 직업 스탯 · 점수 제외 · 미지원)와 함께 보여줍니다.
* **특수 등급 애니메이션**: 일정 점수(극 엔드급) 이상을 달성한 종결급 아이템에는 무지개 빛 애니메이션 효과가 적용됩니다.

### 4. 서버 안정성 및 배포 최적화
* **동시 진단 제한과 대기열**: 동시에 처리하는 진단 수를 제한(asyncio Semaphore)하고, 초과 요청은 대기열에서 순서를 기다립니다. 대기열 상한과 대기 타임아웃을 넘으면 503과 Retry-After로 안내하고 화면이 한 번 자동으로 다시 시도합니다. 대기 중 탭을 닫은 요청은 Nexon API를 호출하지 않습니다.
* **진행 상태 조회**: `/request-status/{request_id}`로 대기 순번과 처리 단계(캐릭터 확인 → 장비 조회 → 결과 생성)를 폴링하여 화면에 표시합니다.
* **IP 레이트리밋**: IP당 진단 요청을 10분 150건, 1시간 600건으로 제한합니다. 사람은 닿지 않는 수치이며 스크립트 남용만 막습니다.
* **오류 매핑**: 넥슨 API 오류 코드(OPENAPI000xx)를 본문에서 읽어 없는 캐릭터 / 키 오류 / 점검 / 호출량 초과를 구분하고, `{"error", "code", "retry_after"}` JSON과 HTTP 상태로 변환합니다. 화면은 메시지와 코드별 힌트를 보여줍니다.

---

## 🛠 기술 스택 (Tech Stack)

### Backend
- **Framework**: FastAPI (Python 3.12+)
- **HTTP Client**: httpx (AsyncClient, 연결 풀 공유)
- **Concurrency**: Asyncio (Semaphore control)
- **Template Engine**: Jinja2

### Frontend
- **CSS Framework**: Tailwind CSS (Medical Grid UI)
- **JS Framework**: Alpine.js (Reactive Data Binding)
- **Design Concept**: Clean White & Blue (Medical Report Style)
- **Design System**: [Pines UI](https://github.com/thedevdojo/pines)(MIT, © DevDojo) 요소의 모양을 가져와 `app/templates/base.html` 의 `.ui-*` 클래스 한 곳에 모아 씁니다. 버튼·입력칸·카드·탭·창의 모양은 거기만 고치면 됩니다
- **Font**: [Pretendard](https://github.com/orioncactus/pretendard)(SIL OFL 1.1) 가변 글꼴. jsDelivr 에서 버전을 고정해 받고 `integrity` 해시로 내용을 확인합니다. 랭크 이름만 Anton(SIL OFL 1.1)이고, 파일을 `static/vendor` 에 두고 직접 서빙

### API
- **Nexon Open API**: 캐릭터 정보 및 장비 데이터 수집

### Tooling
- **의존성 관리**: uv (`pyproject.toml` + `uv.lock`, 배포용 `requirements.txt`는 lock에서 내보냄)
- **린트**: ruff
- **테스트**: unittest, 동작마다 테스트 하나
- **CI**: GitHub Actions (Python 3.12 / 3.13 매트릭스)

---

## 📁 프로젝트 구조 (Structure)

```text
app/
├── main.py                 # FastAPI 서버, 엔드포인트(/, /check-items, /request-status, robots.txt, sitemap.xml)
├── scraper.py              # Nexon Open API 클라이언트, 오류 코드(OPENAPI000xx) 변환
├── errors.py               # 사용자 응답용 예외 AppError (상태 · 메시지 · 코드 · Retry-After)
├── settings.py             # 환경 변수 운영 설정
├── logging_setup.py        # JSON 한 줄 로그 설정, 액세스 로그 끄기
├── rate_limit.py           # IP 단위 슬라이딩 윈도우 제한, 클라이언트 IP 판별
├── request_tracker.py      # 동시 진단 제한, 대기열 상한 · 타임아웃, 진행 상태 추적
├── market_prices.py        # 시장 시세: 번들 TOML 위에 원격 prices.json 을 덮어씀
│
├── analyzer.py             # 장비 평가, 총평, 메큘레이터 지수, 진단 결과 조립(build_report)
├── calculator.py           # 주스탯 판정, 추가옵션 급수, 스타포스 · 놀장 옵션, 불꽃 최대 조합
├── potential.py            # StatContext, 방어구 · 장신구 잠재 줄의 유효 스탯% 환산(convert_line)
├── weapon.py               # 무기 · 보조무기 · 엠블렘의 잠재 · 소울 · 추가옵션을 공격력% 단위로 환산
├── special.py              # 훈장 · 뱃지 · 포켓 · 칭호 · 시드링 판별과 환산
├── scoring_config.py       # app/data/*.toml 로더. 기동 시 필수 키·타입·순서를 검증
│
├── character_profile.py    # 스탯 응답 + 추가 조회(심볼 · 하이퍼 · 유니온 · 헥사 등)로 환산 기준(StatContext) 구성
├── preset_optimizer.py     # 저장 프리셋 조합을 보스 스탯 지수로 비교해 최적 조합 선택
├── preset_projection.py    # 현재 장비와 선택 프리셋의 관측 가능한 차이를 환산 기준에 투영
├── set_projection.py       # 세트 효과 차이 투영 (API 와 대조해 검증된 것만)
├── damage_index.py         # 보스 지수, 고정 프리셋에서의 옵션 교체 모델
├── combat_power.py         # 프리셋 변화율로 API 전투력을 보정하는 간이 지수
├── crit_damage.py          # 전투력 보정용 크리티컬 데미지 합산 (성장 출처만)
│
├── spec_up.py              # 스펙업 추천: 잠재 · 불꽃 · 스타포스 · 교체 · 소울 · 심볼, 100억 메소당 최종뎀 순
├── flame_damage.py         # 환생의 불꽃 결과 분포와 기대 데미지
├── equip_value.py          # 고정 프리셋에서 장비 한 점의 한계 가치 (등급 · 만점과 무관)
├── hexa.py                 # 헥사 강화 순서: 연무장 실측 딜 비중 × 스킬 문구의 레벨별 수치, 조각당 최종뎀 순
│
├── data/
│   ├── classes.toml        # 직업 → 주스탯 표, 직업군(궁수 등)
│   ├── scoring.toml        # 점수 공식 상수 (불꽃 최대치 표, 가중치, 판정값, 주문서 기준)
│   ├── potential.toml      # 잠재 환산 상수, 기준 캐릭터(reference · standard), 특수 부위 최상 기준
│   ├── grades.toml         # 테두리 색 · 총평 랭크 컷오프. 페이지와 응답에 실려 화면이 같은 값을 씀
│   ├── spec_up.toml        # 스펙업 추천 상수 (큐브 · 불꽃 · 소울 비용, 매물 시세, 심볼)
│   ├── starforce_cost.toml # 스타포스 기대 비용 설정 (계산은 app.js)
│   ├── hexa.toml           # 헥사 코어 강화 비용 · 강화 코어 수치 · 스킬 이름 별칭 (출처와 확인 수준은 주석)
│   ├── hexa_classes.json   # 직업별 연무장 실측 (스킬별 딜 비중, 레벨별 수치). tools/hexa 로 생성
│   ├── potential_odds.json # 잠재 · 에디셔널 옵션 확률 (넥슨 공식 확률 안내, tools/potential_odds 로 생성)
│   ├── soul_potential.json # 소울 잠재 옵션 표
│   ├── catalog_items.json  # 교체 추천용 아이템 카탈로그 (scripts/collect_catalog.py 로 생성)
│   └── catalog_sets.json   # 세트 효과 표
├── static/
│   ├── images/             # logo.webp, og.png (공유 미리보기 1200×630), favicon.ico, items/ (카탈로그 아이템 아이콘)
│   ├── js/app.js           # Alpine.js 화면 로직, 비용 계산(스타포스 기대 비용 · 시세), 예산 플랜, 즐겨찾기
│   └── vendor/             # 버전을 고정한 Tailwind · Alpine · Anton 글꼴과 그 라이선스 (CDN 미사용)
└── templates/
    ├── base.html           # 공통 레이아웃, 스타일, 스크립트 로드
    ├── index.html          # 메인 진단 페이지
    └── components/         # 구성 요소
        ├── _header.html        # 검색창, 즐겨찾기, 로딩 단계, 오류 메시지
        ├── _summary.html       # 진단서 머리: 캐릭터, 랭크 판, 전투력 · 지수
        ├── _overall_review.html # 랭크 판 (_summary.html 안에 들어감)
        ├── _equip_grid.html    # 장비 칸 (인게임 장비창 배치)
        ├── _spec_up.html       # 스펙업 추천 탭, 예산 플랜
        ├── _hexa.html          # 헥사 강화 탭: 다음에 올릴 코어, 전체 순서
        ├── _hexa_budget.html   # 헥사 강화 탭의 조각 투자 계획 카드 (_hexa.html 안에 들어감)
        ├── _modals.html        # 아이템 상세, 도움말 모달
        └── _footer.html
tests/                      # unittest (운영 방법은 tests/README.md)
├── test_main.py            # 엔드포인트: 정상 응답 · 오류 JSON · 대기열 503 · 레이트리밋 429 · 끊김 499
├── test_calculator.py · test_weapon.py · test_special.py · test_scoring_config.py    # 점수 공식 · 설정 검증
├── test_preset_optimizer.py · test_preset_projection.py · test_set_projection.py     # 프리셋 · 세트 투영
├── test_combat_power.py · test_damage_index.py · test_equip_value.py                 # 전투력 · 보스 지수 · 장비 가치
├── test_spec_up.py · test_starforce_targets.py · test_hexa.py                        # 스펙업 추천 · 헥사 강화 순서
├── test_scraper.py · test_request_tracker.py · test_rate_limit.py                    # API 오류 · 대기열 · 요청 제한
├── test_market_prices.py · test_settings.py · test_logging_setup.py
└── spec_up_ui.cjs          # Node 로 app.js 의 비용 계산 · 추천 정렬 검증 (브라우저 불필요)
docs/                       # 프리셋 최적화, 세트 효과 검증 범위, 전투력 보정 정책, 효율 감사 기록
scripts/                    # 수동 실행: collect_catalog.py(카탈로그 수집), audit_efficiency.py(수치 감사)
tools/                      # 데이터 생성: potential_odds/(공식 확률표), burst_share/(시드링 구간 딜 비중 실측), hexa/(연무장 기록 수집 · 헥사 데이터 생성과 검증)
.github/workflows/ci.yml    # ruff + unittest + node 테스트 + requirements.txt 동기화 검사
pyproject.toml              # 의존성 · ruff 설정
uv.lock                     # 잠금 파일 (모든 플랫폼 공용)
.python-version             # 3.12 (CI · Render 와 같은 버전)
```

---

## ⚙️ 실행 방법

1. **환경 변수 설정**: `.env` 파일을 생성하고 넥슨 오픈 API 키를 등록합니다.
   ```text
   NEXON_API_KEY=your_api_key_here
   # 선택: robots.txt / sitemap.xml / 공유 미리보기에 쓰는 공개 주소 (기본값 https://meculator.onrender.com)
   SITE_URL=https://your-domain.example
   ```
2. **패키지 설치**: 둘 중 하나를 선택합니다.
   ```bash
   uv sync                           # 권장: .venv 에 lock 그대로 설치 (개발 도구 포함)
   pip install -r requirements.txt   # 또는 배포와 같은 방식
   ```
3. **서버 실행**:
   ```bash
   uv run uvicorn app.main:app --reload
   # pip 로 설치했다면: uvicorn app.main:app --reload
   ```

---

## 🛡 운영 설정

워커 수는 **CPU 수**에 맞춥니다(1 CPU면 `-w 1`). 분석은 CPU 계산이라 워커 하나가 한 번에 하나씩 처리하고(1건 약 0.5초), 스레드로 넘겨 그동안에도 페이지·진행 상태 조회는 응답합니다. CPU 보다 워커를 늘려도 처리량은 늘지 않습니다.

동시 진단 제한, 대기열, 진행 상태, IP 제한은 워커마다 프로세스 메모리에 따로 있습니다. 워커가 여러 개면 제한이 워커 수만큼 느슨해지고, 진행 상태 조회가 다른 워커로 가면 `unknown` 이 나와 진행 표시가 덜 갱신됩니다(진단 결과에는 영향 없음). Render Start Command (1 CPU 기준):
```bash
gunicorn -w 1 -k uvicorn.workers.UvicornWorker app.main:app --timeout 120 --graceful-timeout 30 --max-requests 20000 --max-requests-jitter 2000
```
Python 버전은 저장소 루트의 `.python-version`(3.12, CI 와 같은 버전)으로 고정합니다. Render 대시보드에 `PYTHON_VERSION` 환경 변수가 있으면 그 값이 우선합니다.

진행 상태 폴링 1건도 요청 1건으로 세므로 `--max-requests`는 넉넉히 둡니다. 환경 변수:

| 변수 | 기본값 | 설명 |
|---|---|---|
| `NEXON_API_KEY` | 없음 | Nexon Open API 키 (필수) |
| `SITE_URL` | `https://meculator.onrender.com` | robots.txt / sitemap.xml / 공유 미리보기(og:url · og:image)에 쓰는 공개 주소 |
| `DIAGNOSIS_CONCURRENCY` | `5` | 동시에 Nexon API를 호출하는 진단 수 |
| `QUEUE_MAX_WAITING` | `40` | 대기열 상한. 넘치면 503 `QUEUE_FULL` |
| `QUEUE_WAIT_TIMEOUT` | `8` | 대기열 최대 대기 초. 넘으면 503 `QUEUE_TIMEOUT` |
| `NEXON_CONNECT_TIMEOUT` / `NEXON_READ_TIMEOUT` | `3` / `6` | Nexon API 연결 · 읽기 타임아웃(초) |
| `LOG_FORMAT` | Render에서 `json`, 그 외 `text` | `json`은 한 줄 JSON, `text`는 사람이 읽는 형식 |
| `LOG_LEVEL` | `INFO` | DEBUG / INFO / WARNING / ERROR / CRITICAL |
| `UNSUPPORTED_SUMMARY_INTERVAL` | `3600` | 미지원 옵션 집계 요약을 남기는 주기(초) |
| `RATE_LIMIT_PER_10MIN` / `RATE_LIMIT_PER_HOUR` | `150` / `600` | IP당 `/check-items` 허용 건수. `0`이면 그 창은 끕니다 |
| `CLIENT_IP_XFF_POSITION` | `last` | X-Forwarded-For에서 클라이언트 IP로 쓸 위치 (`last` / `first`) |

### IP 레이트리밋
`/check-items`에만 적용되고 진행 상태 폴링과 정적 파일은 세지 않습니다. 기본값은 사람이 닿을 수 없는 수치로, 스크립트만 막습니다. 국내 통신사 CGNAT처럼 한 IP를 여러 사람이 공유하는 경우를 고려해 메시지에 "같은 네트워크"를 명시하고 429와 `Retry-After`로 안내합니다. 제한에 걸린 요청은 세지 않으므로 기다리면 풀립니다.

클라이언트 IP는 `CF-Connecting-IP`, `True-Client-IP`가 있으면 그 값을, 없으면 `X-Forwarded-For`의 **맨 오른쪽** 값을 씁니다. 맨 왼쪽 값은 클라이언트가 위조할 수 있기 때문입니다. 배포 환경에서 어느 헤더가 쓰였는지는 `diagnosis` 로그의 `ip_source`로 확인할 수 있고, `client_ip_hash`는 IP의 SHA-256 앞 12자리라 본인 IP를 같은 방식으로 해시해 비교하면 판별이 맞는지 검증할 수 있습니다.

### 로그
서버 기동 시 루트 로거를 JSON 한 줄 형식으로 통일하고, 진행 상태 폴링까지 전부 찍던 uvicorn 액세스 로그는 끕니다. 대신 이벤트 단위로 남깁니다.

| 이벤트 | 레벨 | 내용 |
|---|---|---|
| `diagnosis` | INFO (5xx · 혼잡은 WARNING) | 진단 1건당 1줄. `request_id`, `outcome`, `http_status`, `code`, `queue_wait_ms`, `nexon_ms`, `analysis_ms`, `total_ms`, `character_class`, `character_level`, `item_count`, `response_bytes`, `unsupported_count`, `unsupported_top`, 대기열 상태(`active`, `waiting`, `service_time_ema`). 캐릭터 이름은 남기지 않습니다 |
| `unsupported_option_first_seen` | WARNING | 점수에 반영하지 못한 옵션 문자열을 프로세스에서 처음 봤을 때 1회 |
| `unsupported_options_summary` | INFO | 주기마다 미지원 옵션 상위 20개와 누적 건수 |
| `Nexon API rejected ...` | CRITICAL | 키 오류 · 권한 없음 · 잘못된 경로. 1분에 1회로 제한 |

### 오류 응답
사용자 오류는 모두 `{"error": 메시지, "code": 코드, "retry_after": 초}` 형태이며 `retry_after`가 있으면 `Retry-After` 헤더도 함께 갑니다.

| 코드 | 상태 | 뜻 |
|---|---|---|
| `INVALID_NICKNAME` | 400 | 닉네임이 될 수 없는 입력(빈 값 · 공백 포함 · 12자 초과). Nexon API 를 호출하지 않습니다 |
| `CHARACTER_NOT_FOUND` | 404 | 없는 닉네임 (Nexon OPENAPI00004) |
| `OPENAPI00005` / `OPENAPI00002` / `OPENAPI00006` | 503 / 503 / 502 | 잘못된 키 · 권한 없음 · 잘못된 경로. 운영자 확인 필요, CRITICAL 로그 |
| `OPENAPI00007` | 429 | Nexon 호출량 초과 |
| `OPENAPI00009` / `OPENAPI00010` / `OPENAPI00011` | 503 | 데이터 준비 중 · 게임 점검 · API 점검 |
| `NEXON_TIMEOUT` / `NEXON_UNREACHABLE` | 504 / 502 | Nexon 응답 지연 · 연결 실패 |
| `QUEUE_FULL` / `QUEUE_TIMEOUT` | 503 | 대기열 초과 · 대기 시간 초과. 화면이 Retry-After 뒤 1회 자동 재시도 |
| `RATE_LIMITED` | 429 | 같은 IP에서 짧은 시간에 너무 많은 진단 요청 |

---

## 🧪 개발 · 테스트

```bash
uv run ruff check .                                   # 린트
uv run python -m unittest discover -s tests -t .      # 전체 테스트
```

### 점수 데이터 수정
옵션은 세 갈래로 나뉩니다. 환산 규칙이 있는 옵션(recognized), `scoring.toml`의 `potential.ignored_keywords`에 든 점수 제외 옵션(ignored), `relevant_keywords`에 없는 다른 직업 스탯(other_stat)이며, 어디에도 속하지 않는 옵션만 "미지원"으로 로그에 집계됩니다. 미지원 옵션을 지원하려면 `app/potential.py`의 `convert_line`(무기는 `app/calculator.py`의 `analyze_weapon_potential_score`)에 인식 규칙과 환산 근거 문구를 추가하고 상수는 `potential.toml`(무기는 `scoring.toml`)에 둡니다.

점수 상수와 등급 컷은 코드가 아니라 `app/data/*.toml`에 있습니다. 필수 키 · 타입 · 구간 순서 · 규칙 필드는 기동 시 검증되어 틀리면 서버가 뜨지 않습니다. 값을 바꾸면 모든 캐릭터의 결과가 바뀌므로, 배포 전에 실제 캐릭터 몇 명의 `build_report` 결과를 변경 전후로 비교해 의도한 차이만 있는지 확인하세요. 비교용 스냅샷은 저장소에 두지 않습니다.

### 의존성 변경
`pyproject.toml`을 고친 뒤 lock과 배포용 requirements를 함께 갱신합니다. CI가 둘의 동기화 여부를 검사합니다.
```bash
uv lock
uv export --format requirements-txt --no-dev --no-hashes --quiet > requirements.txt
```

---
