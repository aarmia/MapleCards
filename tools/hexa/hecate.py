"""솔 헤카테 본체의 '1레벨 ÷ 30레벨' 데미지 비를 연무장 기록에서 역산합니다 (hexa.toml [hecate_measured] 의 값).
본체 문구는 API 에 "0%의 데미지로 0번"으로 내려와 읽을 수 없습니다. 같은 기록의 스틱스(문구: (100 + 4 × 레벨)% )와 타격당 딜을 견주면
캐릭터 스펙과 10·20레벨 추가 효과가 상쇄돼 본체의 레벨별 퍼뎀 비만 남습니다. 레벨에 직선이라고 보고 1레벨 값으로 되돌립니다.
기간 5(2026-10) 이후 기록만 씁니다: 그 전에는 본체가 직업 공통이었습니다. 이름은 다루지 않습니다.
사용: python tools/hexa/hecate.py <수집 폴더…>   → 직업 · 값 · 20레벨 미만 기록 수 · 오차(부트스트랩 표준오차)
"""
import collections
import json
import random
import statistics
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
MAX_LEVEL, MIN_PERIOD = 30, 5
seen, top, low = set(), collections.defaultdict(list), collections.defaultdict(list)
for folder in map(Path, sys.argv[1:]):
    for path in sorted([*folder.glob("replays/*.json"), *folder.glob("*.json")]):
        record = json.loads(path.read_text(encoding="utf-8"))
        replay = record.get("replay") or {}
        if not replay.get("replay_id") or replay["replay_id"] in seen or "info" not in record or (replay.get("period_no") or 0) < MIN_PERIOD:
            continue
        seen.add(replay["replay_id"])
        cores = record["info"]["hexa_matrix_object"]["hexa_core_object"]["character_hexa_core_equipment"]
        level = next((core["hexa_core_level"] for core in cores if core["hexa_core_name"] == "솔 헤카테"), 0)
        stats = {row["skill_name"]: row for row in record["result"]["skill_statistic"]}
        body, styx = stats.get("솔 헤카테"), stats.get("솔 헤카테 : 스틱스")
        if not (level and body and styx and body.get("attack_count") and styx.get("attack_count") and styx["damage"]):
            continue
        value = (body["damage"] / body["attack_count"]) / (styx["damage"] / styx["attack_count"]) * (100 + 4 * level)
        job = record["info"]["basic_object"]["character_class"]
        if level == MAX_LEVEL:
            top[job].append(value)
        elif level < 20:  # 20레벨 이상은 30레벨과 가까워 1레벨 값으로 되돌릴 때 잡음이 커집니다
            low[job].append((level, value))


def first(tops, lows):
    base = statistics.median(tops)
    return statistics.median((value / base - (level - 1) / (MAX_LEVEL - 1)) / (1 - (level - 1) / (MAX_LEVEL - 1)) for level, value in lows)


random.seed(1)
for job in sorted(top):
    if len(top[job]) < 5 or len(low[job]) < 3:
        print(f"{job}: 기록 부족 (30레벨 {len(top[job])}개 · 20레벨 미만 {len(low[job])}개)")
        continue
    draws = [first(random.choices(top[job], k=len(top[job])), random.choices(low[job], k=len(low[job]))) for _ in range(500)]
    print(f"{job}: {first(top[job], low[job]):.3f} · 20레벨 미만 {len(low[job])}개 · 30레벨 {len(top[job])}개 · 오차 ±{statistics.pstdev(draws):.3f}")
