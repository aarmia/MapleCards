"""헥사 데이터(build.py 의 입력)를 모읍니다: 직업 랭킹을 훑어 연무장 기록과 레벨별 6차 스킬 문구를 저장합니다.
캐릭터 이름은 저장·출력하지 않고 '직업-쪽-순번' 라벨만 씁니다.

사용: python tools/hexa/collect.py <출력 폴더> <직업[=랭킹 값]:시작쪽:끝쪽,…> [--target N] [--min-period P]
  예: python tools/hexa/collect.py data 렌:1:25,나이트워커=기사단-나이트워커:1:12,아크메이지(불,독)=마법사-아크메이지(불,독):1:3
  직업 사이는 쉼표로 나눕니다 (괄호 안의 쉼표는 이름의 일부). 같은 직업을 쪽 범위만 달리해 여러 번 적을 수 있습니다.
  랭킹 값   /ranking/overall 의 class 값. 안 주면 '<직업>-전체 전직'. 하위 직업이 있는 계열은 '기사단-나이트워커'처럼 줘야 하고,
            틀린 값을 주면 API 가 전체 랭킹을 돌려줍니다 (그래서 기록 속 직업이 다르면 버리고 건수를 출력합니다).
  --target  직업마다 '헥사 만렙이 아닌' 기록을 이만큼 모으면 멈춥니다 (기본 40). 만렙 기록은 상위 쪽에서 함께 모입니다.
  --min-period  이 기간 이후의 기록만 씁니다 (기본 5).
한 계정의 다른 캐릭터 기록이 함께 조회되므로, 기록 속 직업이 훑는 직업과 다르면 버립니다.
API 키는 .env 의 NEXON_API_KEY 를 쓰며 출력하지 않습니다. 랭커 1명당 2회, 기록 1개당 2회, 5명마다 문구 표본 2회를 호출합니다.
"""
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

NAME_KEYS = ("character_name", "guild_name", "character_guild_name")
MAX_CORE_SUM = 400  # 이보다 낮으면 '만렙이 아닌' 기록으로 셉니다


def strip_names(node):
    """저장 전 캐릭터·길드 이름 필드를 지웁니다."""
    if isinstance(node, dict):
        return {key: ("" if key in NAME_KEYS else strip_names(value)) for key, value in node.items()}
    if isinstance(node, list):
        return [strip_names(value) for value in node]
    return node


def option(name: str, default: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    out = Path(sys.argv[1])
    (out / "replays").mkdir(parents=True, exist_ok=True)
    (out / "skills").mkdir(parents=True, exist_ok=True)
    target, min_period = int(option("--target", "40")), int(option("--min-period", "5"))
    client = httpx.Client(base_url="https://open.api.nexon.com/maplestory/v1",
                          headers={"x-nxopen-api-key": os.environ["NEXON_API_KEY"]}, timeout=20)
    date = (dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date() - dt.timedelta(days=1)).isoformat()
    calls = limited = 0

    def get(path, **params):
        nonlocal calls, limited
        for attempt in range(4):
            time.sleep(0.05)
            calls += 1
            try:
                response = client.get(path, params=params)
            except httpx.HTTPError:
                time.sleep(3)
                continue
            if response.status_code == 429:
                limited += 1
                time.sleep(2 + attempt * 3)
                continue
            return response.json() if response.status_code == 200 else None
        return None

    for spec in re.split(r",(?![^(]*\))", sys.argv[2]):
        head, first, last = spec.rsplit(":", 2)
        name, _, rank = head.partition("=")
        low = sum(json.loads(path.read_text(encoding="utf-8")).get("core_sum", MAX_CORE_SUM) < MAX_CORE_SUM for path in (out / "replays").glob(f"{name}-*.json"))
        for page in range(int(first), int(last) + 1):
            if low >= target:
                break
            rows = (get("/ranking/overall", date=date, page=page, **{"class": rank or f"{name}-전체 전직"}) or {}).get("ranking") or []
            if not rows:
                break
            found = other = 0
            for index, row in enumerate(rows):
                label = f"{name}-p{page:03d}-{index:03d}"
                ocid = (get("/id", character_name=row["character_name"]) or {}).get("ocid")
                if not ocid:
                    continue
                if index % 5 == 0 and name in (row.get("class_name"), row.get("sub_class_name")):  # 레벨별 문구 표본
                    skill = get("/character/skill", ocid=ocid, character_skill_grade="6") or {}
                    hexa = get("/character/hexamatrix", ocid=ocid) or {}
                    sample = {"class": name, "label": label, "level": row.get("character_level"),
                              "cores": hexa.get("character_hexa_core_equipment") or [],
                              "skills": [{key: item.get(key) for key in ("skill_name", "skill_level", "skill_effect", "skill_effect_next")}
                                         for item in skill.get("character_skill") or []]}
                    (out / "skills" / f"{label}.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
                replays = [item for item in ((get("/battle-practice/replay-id", ocid=ocid) or {}).get("replay_list") or [])
                           if (item.get("period_no") or 0) >= min_period]
                if not replays:
                    continue
                latest = max(replays, key=lambda item: (item.get("period_no") or 0, item.get("register_date") or ""))
                result = get("/battle-practice/result", replay_id=latest["replay_id"])
                info = get("/battle-practice/character-info", replay_id=latest["replay_id"])
                if not (result and info):
                    continue
                if (info.get("basic_object") or {}).get("character_class") != name:
                    other += 1
                    continue
                cores = ((info.get("hexa_matrix_object") or {}).get("hexa_core_object") or {}).get("character_hexa_core_equipment") or []
                core_sum = sum(core.get("hexa_core_level") or 0 for core in cores)
                record = strip_names({"class": name, "label": label, "core_sum": core_sum, "replay": latest, "result": result, "info": info})
                (out / "replays" / f"{label}.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
                found += 1
                low += core_sum < MAX_CORE_SUM
            print(f"{name} {page}쪽: 기록 {found}개 (다른 직업 기록 {other}개 버림), 만렙 미만 누적 {low}/{target}, 누적 호출 {calls}회 (호출 한도 초과 {limited}회)", flush=True)


if __name__ == "__main__":
    main()
