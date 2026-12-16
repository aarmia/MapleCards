"""이미 모은 연무장 기록의 스킬 사용 시각(타임라인)을 받아 둡니다. 사용: python tools/hexa/timeline.py <저장 폴더> <직업,직업…> <수집 폴더…>

기록의 replay_id 로 /battle-practice/skill-timeline 만 부릅니다 (기록당 1회 + 쪽 수). 이름은 저장하지 않고, API 키는 출력하지 않습니다.
"""
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
out, classes, folders = Path(sys.argv[1]), set(re.split(r",(?![^(]*\))", sys.argv[2])), sys.argv[3:]
client = httpx.Client(base_url="https://open.api.nexon.com/maplestory/v1", headers={"x-nxopen-api-key": os.environ["NEXON_API_KEY"]}, timeout=20)
calls = 0


def get(**params):
    global calls
    for attempt in range(4):
        time.sleep(0.05)
        calls += 1
        try:
            response = client.get("/battle-practice/skill-timeline", params=params)
        except httpx.HTTPError:
            time.sleep(3)
            continue
        if response.status_code == 429:
            time.sleep(2 + attempt * 3)
            continue
        return response.json() if response.status_code == 200 else None
    return None


saved = failed = 0
for folder in map(Path, folders):
    for path in sorted([*folder.glob("replays/*.json"), *folder.glob("*.json")]):
        record = json.loads(path.read_text(encoding="utf-8"))
        name = ((record.get("info") or {}).get("basic_object") or {}).get("character_class")
        rid = (record.get("replay") or {}).get("replay_id")
        target = out / f"{rid}.json"
        if name not in classes or not rid or target.exists():
            continue
        first = get(replay_id=rid)
        if not first:
            failed += 1
            continue
        rows = first.get("skill_timeline") or []
        for page in range(2, (first.get("total_page_no") or 1) + 1):
            rows += (get(replay_id=rid, page_no=page) or {}).get("skill_timeline") or []
        target.write_text(json.dumps({"class": name, "rows": [{"skill_name": row.get("skill_name"), "elapse_time": row.get("elapse_time")} for row in rows]}, ensure_ascii=False), encoding="utf-8")
        saved += 1
print(f"타임라인 {saved}개 저장 · 실패 {failed}개 · 호출 {calls}회")
