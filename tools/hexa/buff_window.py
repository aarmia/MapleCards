"""버프를 쓴 시각부터 지속시간 동안의 딜 비중을 연무장 기록으로 잽니다 (tools/burst_share/analyze.py 와 같은 방법).
hexa.toml 스탯 버프 효과의 uptime 이 이 값(상한의 기록별 중앙값)입니다. 예: … -- "은월:프리드의 가호:300:60:90" "캐논마스터:파이렛 플래그:0:60"
사용: python tools/hexa/buff_window.py <타임라인 폴더(timeline.py 의 출력)> <수집 폴더…> -- <직업:타임라인 스킬 이름(일부):최소 간격초:지속초[:지속초]…>
  최소 간격 = 앞 사용에서 이 시간 안의 재사용은 같은 버프로 봅니다 (프리드의 가호 VI 의 무적용 재사용 등).
  하한 = 타임라인에 없는 연타 딜이 시간에 고르게 들어감, 상한 = 타임라인 스킬과 같은 비율로 구간에 몰림.
  최종 데미지 버프는 지속초를 "지속초=그 구간의 최종 데미지 %"로 적습니다 (짧은 구간부터. 예: "제로:리미트 브레이크:100:25=46:30=46").
  잰 딜에는 버프가 이미 곱해져 있어, 구간 딜을 (1 + 최종 데미지)로 나눈 "버프 뺀 몫"(하한·상한 가운데 값 기준)이 hexa.toml 의 uptime 입니다.
"""
import collections
import itertools
import json
import statistics
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
cut = sys.argv.index("--")
timelines, folders, specs = Path(sys.argv[1]), sys.argv[2:cut], sys.argv[cut + 1:]
records = {}
for folder in map(Path, folders):
    for path in sorted([*folder.glob("replays/*.json"), *folder.glob("*.json")]):
        record = json.loads(path.read_text(encoding="utf-8"))
        rid = (record.get("replay") or {}).get("replay_id")
        if rid and (timelines / f"{rid}.json").exists() and str((record.get("result") or {}).get("end_type")) == "1":
            records[rid] = record
for spec in specs:
    job, key, gap, *parts = spec.split(":")
    lengths = [part.split("=")[0] for part in parts]
    buffs = [float(part.split("=")[1]) for part in parts if "=" in part]
    rows = collections.defaultdict(list)
    names = collections.Counter()
    for rid, record in records.items():
        if record["info"]["basic_object"]["character_class"] != job:
            continue
        timeline = json.loads((timelines / f"{rid}.json").read_text(encoding="utf-8"))["rows"]
        result = record["result"]
        total, play = result["total_damage"], result["total_play_time"] / 1000
        starts = []
        for at in sorted(row["elapse_time"] / 1000 for row in timeline if key in (row["skill_name"] or "")):
            if not starts or at - starts[-1] >= float(gap):
                starts.append(at)
        names.update(row["skill_name"] for row in timeline if key in (row["skill_name"] or ""))
        rows["casts"].append(len(starts))
        if not starts:
            continue
        stats = {row["skill_name"]: row["damage"] for row in result["skill_statistic"]}
        casts = collections.Counter(row["skill_name"] for row in timeline if row["skill_name"] in stats)
        timed_total = sum(stats[name] for name in casts)
        rows["interval"].append((starts[-1] - starts[0]) / (len(starts) - 1) if len(starts) > 1 else play)
        rows["first"].append(starts[0])
        rows["play"].append(play)
        rows["timed"].append(timed_total / total)
        mids = []
        for length in map(float, lengths):
            timed_in = sum(stats[row["skill_name"]] / casts[row["skill_name"]] for row in timeline
                           if row["skill_name"] in casts and any(s <= row["elapse_time"] / 1000 < s + length for s in starts))
            window = sum(min(s + length, play) - s for s in starts)
            rows[f"{length:g}초 시간"].append(window / play)
            rows[f"{length:g}초 하한"].append((timed_in + (total - timed_total) * window / play) / total)
            rows[f"{length:g}초 상한"].append((timed_in + (total - timed_total) * (timed_in / timed_total if timed_total else 0)) / total)
            mids.append((rows[f"{length:g}초 하한"][-1] + rows[f"{length:g}초 상한"][-1]) / 2)
        if len(buffs) == len(lengths):
            bare = [(now - before) / (1 + buff / 100) for before, now, buff in zip([0, *mids], mids, buffs)]
            for length, inside in zip(lengths, itertools.accumulate(bare)):
                rows[f"{float(length):g}초 버프 뺀 몫"].append(inside / (sum(bare) + 1 - mids[-1]))
    print(f"== {job} · '{key}' ({dict(names.most_common(3))}): 기록 {len(rows['casts'])}개 · 쓴 기록 {len(rows['interval'])}개")
    if rows["interval"]:
        print(f"   사용 횟수 중앙값 {statistics.median(rows['casts'])} · 사용 간격 {statistics.median(rows['interval']):.0f}초(한 번이면 측정 시간) · 첫 사용 {statistics.median(rows['first']):.0f}초 · 측정 시간 {statistics.median(rows['play']):.0f}초 · 타임라인 스킬의 딜 몫 {statistics.median(rows['timed']) * 100:.0f}%")
        for length in lengths:
            print(f"   {length}초 구간: 시간 몫 {statistics.median(rows[f'{float(length):g}초 시간']) * 100:.1f}% · 딜 비중 하한 {statistics.median(rows[f'{float(length):g}초 하한']) * 100:.1f}% ~ 상한 {statistics.median(rows[f'{float(length):g}초 상한']) * 100:.1f}%"
                  + (f" · 버프 뺀 몫 {statistics.median(rows[f'{float(length):g}초 버프 뺀 몫']) * 100:.2f}%" if len(buffs) == len(lengths) else ""))
