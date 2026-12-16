"""연무장 기록으로 직업별 헥사 데이터(app/data/hexa_classes.json)를 만들고, 모델이 실측과 얼마나 맞는지 출력합니다.

사용: python tools/hexa/build.py <수집 폴더> [<수집 폴더>…] --classes 나이트워커,렌,카데나 [--write]
  수집 폴더 = collect.py 의 출력 (replays/*.json, skills/*.json) 또는 기록 JSON 만 든 폴더. 캐릭터 이름은 들어 있지 않습니다.
  --write 를 주지 않으면 검증 결과만 출력합니다.

만드는 값 (직업마다)
- cores: 코어 이름·종류·연결 스킬. 연결 스킬마다
    share = 헥사 만렙 기록에서 그 스킬이 차지한 딜 비중의 중앙값 (전체 합이 1이 되게 맞춤. 코어에 안 잡힌 딜은 1 − 합)
    p30 · p1 = 문구의 '데미지% × 타수' 합 (30레벨 · 1레벨). 1레벨 문구가 없으면 가장 낮은 레벨에서 직선으로 늘립니다
    p0 = 마스터리 코어·공용 코어를 안 찍었을 때 쓰는 4차·5차 스킬(이름에서 ' VI'를 뗀 스킬)의 같은 값. 1레벨 값보다 크면 1레벨 값
    flat = 다른 코어의 "%p" 패시브가 이 스킬에 더해 주는 데미지 ÷ 이 스킬의 타격당 데미지 (둘 다 30레벨)
    text = 문구를 읽을 스킬 이름 (연결 스킬 이름과 다를 때만)
- third: 세 번째 스킬 코어 이름 (비용표가 다릅니다)
- effects: 다른 스킬의 딜을 바꾸는 효과. hexa.toml 의 [[effect.직업]] 설정에 문구에서 읽은 레벨별 값(values, 0~30레벨)을 붙입니다.
    문구를 못 모은 레벨은 양옆 값 사이를 직선으로 채웁니다.
    문구의 "[패시브 효과 : ○○ 데미지 N%p 증가]"는 설정 없이 찾아 넣습니다 (pattern 없음. passives_of 참고)
- loose: 코어의 연결 스킬이 아닌데 효과의 대상인 스킬(4차 파이널 어택 등)의 통계 이름 → 딜 비중
검증: 기록마다 '헥사를 만렙으로 되돌린 DPS ÷ 전투력'이 만렙 기록의 값과 같아지는지 봅니다 (허수아비 방어율 380% 가정).
"""
import collections
import datetime as dt
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from app.hexa import HEXA, MAX_LEVEL, affects, core_ratio, effect_scale, power  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
DUMMY_DEFENSE = 3.8
_PASSIVE = re.compile(r"\[패시브 효과 : ([^\[\]]+)\]")
_ITEM = re.compile(r"(.+?)의? (?:스킬 )?데미지 (\d+(?:\.\d+)?)%p(?: 증가)?")  # "스나이핑 VI 데미지 90%p" · "블래스트 VI의 데미지 80%p 증가"
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_DAMAGE = re.compile(r"(\d+(?:\.\d+)?)%의? (?:폭발 )?데미지")  # 타격 한 번의 데미지%


def load(folders, classes):
    records, texts = collections.defaultdict(list), collections.defaultdict(lambda: collections.defaultdict(dict))
    raws = collections.defaultdict(lambda: collections.defaultdict(dict))  # 직업 → 스킬 → 레벨 → 문구 (효과 값을 읽는 데 씁니다)
    boosts, seen = {}, set()
    rows = collections.defaultdict(list)  # 직업 → (날짜, 연결 스킬, 스킬, 레벨, 문구). 문구 표본(오늘의 문구)은 날짜 "9999"
    for folder in map(Path, folders):
        for path in sorted([*folder.glob("replays/*.json"), *folder.glob("*.json")]):
            record = json.loads(path.read_text(encoding="utf-8"))
            info, result, replay = record.get("info") or {}, record.get("result") or {}, record.get("replay") or {}
            name = (info.get("basic_object") or {}).get("character_class")  # 라벨이 아니라 기록 속 직업을 믿습니다
            if str(result.get("end_type")) != "1" or not result.get("total_damage"):
                continue
            if replay.get("period_no", 99) < HEXA.get("since", {}).get(name, 0):  # 딜 구조가 바뀌기 전의 기록
                continue
            if replay.get("replay_id") in seen:  # 같은 기록이 여러 수집 폴더에 있으면 한 번만 씁니다
                continue
            seen.add(replay.get("replay_id") or path)
            linked = links(info["hexa_matrix_object"]["hexa_core_object"]["character_hexa_core_equipment"])
            rows[name] += [(replay.get("register_date") or "", linked, skill, skill.get("skill_level"), skill.get("skill_effect"))
                           for skill in info["skill_object"]["character_skill"]]
            if name in classes:
                records[name].append(record)
        for path in sorted(folder.glob("skills/*.json")):
            sample = json.loads(path.read_text(encoding="utf-8"))
            linked = links(sample["cores"])
            rows[sample["class"]] += [("9999", linked, skill, level, text) for skill in sample["skills"]
                                      for level, text in ((skill.get("skill_level"), skill.get("skill_effect")),
                                                          ((skill.get("skill_level") or 0) + 1, skill.get("skill_effect_next")))]
    for name, group in rows.items():
        # 밸런스 패치로 수치가 바뀐 스킬은 바뀐 뒤의 문구만 씁니다 (먼저 읽은 문구를 쓰면 패치 전후 레벨이 섞여 레벨별 표가 깨집니다. 예: 블래스터 리볼빙 캐논 VI).
        # 같은 스킬·레벨에서 한 수치가 마지막으로 보인 날이 다른 수치가 처음 보인 날보다 앞서면 옛 문구입니다.
        # 옛 문구가 마지막으로 보인 날 뒤에 새 수치가 처음 보인 날을 패치 뒤 첫날로 보고, 그날부터의 문구만 씁니다.
        # (한 캐릭터에 같은 이름·다른 문구가 함께 있는 스킬은 날짜가 겹쳐 그대로 둡니다. 예: 카이저 윙비트 VI, 5차와 이름이 같은 "○○ 강화")
        group.sort(key=lambda row: row[0], reverse=True)  # 최신 문구부터
        span = collections.defaultdict(dict)  # (스킬, 레벨) → 문구 속 수치 → [처음 보인 날, 마지막으로 보인 날]
        for date, _, skill, level, text in reversed(group):
            if text and level:
                span[(skill["skill_name"], level)].setdefault(tuple(_NUMBER.findall(text)), [date, date])[1] = date
        old, fresh = collections.defaultdict(str), collections.defaultdict(list)  # 스킬 → 옛 문구가 마지막으로 보인 날 / 새 수치가 처음 보인 날들
        for (skill_name, _), found in span.items():
            newest = max(first for first, _ in found.values())
            if stale := [last for _, last in found.values() if last < newest]:
                old[skill_name] = max(old[skill_name], *stale)
                fresh[skill_name].append(newest)
        since = {skill_name: min(date for date in fresh[skill_name] if date > last) for skill_name, last in old.items()}
        changed = sorted(set(since) & set().union(*(row[1] for row in group)))
        if changed and name in classes:
            print(f"{name}: 패치로 문구가 바뀐 연결 스킬 {len(changed)}개 (그날부터의 문구만 씀): " + ", ".join(f"{skill} {since[skill][:10]}~" for skill in changed))
        for date, linked, skill, level, text in group:
            if date >= since.get(skill["skill_name"], ""):
                note(texts[name], raws[name], boosts, linked, skill, level, text)
    return records, texts, raws, boosts


def links(cores):
    return {link["hexa_skill_id"] for core in cores or [] for link in core["linked_skill"]}


def note(bank, raw, boosts, linked, skill, level, text):
    if not text or not level:
        return
    name = skill["skill_name"]
    raw[name].setdefault(level, text)
    boost = re.fullmatch(r".+의 최종 데미지 (\d+)% 증가", text.strip()) if name in linked and name.endswith(" 강화") else None
    if boost:  # 5차 강화 코어의 같은 이름 스킬(최대 60레벨)과 섞이지 않게 헥사 연결 스킬만 봅니다
        boosts.setdefault(level, set()).add(int(boost[1]))
    elif power(text):
        bank[name].setdefault(level, power(text))


def view(record):
    info = record["info"]
    stats = {row["stat_name"]: row["stat_value"] for row in info["stat_object"]["basic_stat_object"]["final_stat"]}
    cores = info["hexa_matrix_object"]["hexa_core_object"]["character_hexa_core_equipment"] or []
    return stats, cores, {skill["skill_name"]: skill for skill in info["skill_object"]["character_skill"]}


def matcher(cores, alias):
    """연무장 스킬 통계 이름 → 연결 스킬 이름. 같은 이름, '연결 이름 : 파생' 꼴, alias 표 순으로 찾습니다."""
    linked = sorted({link["hexa_skill_id"] for core in cores for link in core["linked_skill"]}, key=len, reverse=True)

    def find(name):
        if name in alias:
            return alias[name]
        for target in linked:
            base = target.removesuffix(" 강화")
            if name == base or name.startswith((base + " ", base + ":")):
                return target
        return None
    return find


def fill(known):
    """레벨 → 값 을 0~30레벨 표로. 빈 레벨은 양옆 값 사이를 직선으로 채웁니다."""
    marks, values = sorted(known), []
    for level in range(MAX_LEVEL + 1):
        low, high = max(mark for mark in marks if mark <= level), min(mark for mark in marks if mark >= level)
        values.append(round(known[low] + (known[high] - known[low]) * (level - low) / ((high - low) or 1), 2))
    return values


def passive_items(text):
    return [(found[1], float(found[2])) for clause in _PASSIVE.findall((text or "").replace("\n", " "))
            for part in clause.split(", ") if (found := _ITEM.fullmatch(part.strip()))]


def passives_of(raw, cores, find):
    """문구의 "[패시브 효과 : ○○ 데미지 N%p 증가]"를 효과로 바꿉니다. (효과 목록, 연결 스킬이 아닌 대상 이름들)

    대상의 딜 ∝ (대상 문구의 타격당 데미지% 평균 + 다른 코어의 같은 패시브 30레벨 값) + 이 패시브의 값(레벨).
    한 대상에 값이 여러 개면("스나이핑 VI 90%p, 인핸스 스나이핑 VI 132%p …") 평균을 씁니다: 구성 타격의 실제 사용 비율은 모릅니다.
    대상 이름은 뒤 낱말을 떼어 가며 연결 스킬·alias 에서 찾습니다 ("인핸스 스나이핑 VI 추가타" → "인핸스 스나이핑 VI").
    """
    def resolve(item):
        words = item.split(" ")
        return next((target for end in range(len(words), 0, -1) if (target := find(" ".join(words[:end])))), None)

    source_of = {skill["name"]: skill.get("text") or skill["name"] for core in cores for skill in core["skills"]}
    found = {}  # (코어, 문구 스킬, 대상) → 레벨 → [값…]
    for core in cores:
        for source in dict.fromkeys(source_of[skill["name"]] for skill in core["skills"]):
            for level, text in (raw.get(source) or {}).items():
                for item, value in passive_items(text) if level <= MAX_LEVEL else []:
                    found.setdefault((core["name"], source, resolve(item) or item), {}).setdefault(level, []).append(value)
            origin = raw.get(source.removesuffix(" VI")) if source.endswith(" VI") else None  # 0레벨 = 4차 원본의 같은 대상 값
            for item, value in passive_items(origin[max(origin)]) if origin else []:
                key = (core["name"], source, resolve(item) or resolve(item + " VI") or item)
                if key in found:
                    found[key].setdefault(0, []).append(value)
    tables = {key: fill({0: 0.0} | {level: statistics.mean(values) for level, values in levels.items()})
              for key, levels in found.items() if MAX_LEVEL in levels}
    built, loose, flat = [], set(), collections.Counter()
    for (core, source, target), values in tables.items():
        text = raw.get(source_of.get(target, target)) or {}
        top = max((level for level in text if level <= MAX_LEVEL), default=max(text, default=0))  # 4차 스킬은 30레벨이 넘습니다
        hits = [float(value) for value in _DAMAGE.findall(text[top])] if text else []
        if not hits:
            print(f"   패시브 뺌: {core} → {target} (대상 문구에서 데미지%를 못 읽음)")
            continue
        others = sum(other[MAX_LEVEL] for key, other in tables.items() if key[2] == target and key != (core, source, target))
        built.append({"core": core, "text": source, "base": round(statistics.mean(hits) + others, 2), "uptime": 1, "targets": [target], "values": values})
        flat[target] += values[-1] / statistics.mean(hits)
        if target not in source_of:
            loose.add(target)
        print(f"   패시브: {core} → {target}{'' if target in source_of else ' (연결 스킬 아님)'} · 값 {values[0]:g} → {values[-1]:g}%p · 바탕 {built[-1]['base']:g}%"
              f" · 문구로 읽은 레벨 {len(found[(core, source, target)]) - (0 in found[(core, source, target)])}개")
    for skill in (skill for core in cores for skill in core["skills"] if flat[skill["name"]]):
        skill["flat"] = round(flat[skill["name"]], 4)
    return built, loose


def effects_of(name, raw, cores, loose):
    """hexa.toml 의 효과 설정에 문구에서 읽은 레벨별 값을 붙입니다. 30레벨 값을 못 읽은 효과는 뺍니다. loose = 연결 스킬이 아니지만 딜이 있는 대상(통계 이름)"""
    names = {skill["name"] for core in cores for skill in core["skills"]} | loose
    built = []
    for config in HEXA.get("effect", {}).get(name, []) + [config for config in HEXA.get("effect", {}).get("공용", [])
                                                         if config["core"] in {core["name"] for core in cores}]:  # 공용 = 직업군 공용 코어
        known = {0: float(config["zero"])} | {int(level): float(value) for level, value in config.get("known", {}).items()}  # known = 문구를 못 모은 레벨의 값
        for level, text in (raw.get(config["text"]) or {}).items():
            if level <= MAX_LEVEL and (found := re.search(config["pattern"], text)):
                known[level] = float(found[1])
        missing = [] if config["targets"] == "*" else sorted(set(config["targets"]) - names)
        if MAX_LEVEL not in known or missing or config["core"] not in {core["name"] for core in cores}:
            print(f"   효과 뺌: {config['core']} ({config['pattern']}) · 30레벨 값 {'있음' if MAX_LEVEL in known else '없음'} · 없는 대상 {missing}")
            continue
        values = fill(known)
        if isinstance(config["targets"], dict):  # 대상마다 uptime 이 다른 효과 (복사형 버프의 복사율): 대상 하나에 효과 하나로 풉니다
            rates = [([target], rate) for target, rate in config["targets"].items()]
        else:
            uptime = config["uptime"].get(name, config["uptime"]["default"]) if isinstance(config["uptime"], dict) else config["uptime"]  # 직업별 실측이 있는 공용 효과
            rates = [(config["targets"], uptime)]
        built += [{key: config[key] for key in ("core", "text", "pattern", "base", "targets", "stat") if key in config} | {"targets": targets, "uptime": uptime, "values": values}
                  for targets, uptime in rates]
        print(f"   효과: {config['core']} → {config['targets'] if config['targets'] == '*' else len(config['targets'])} · 값 {values[0]:g}(0레벨) → {values[-1]:g}(30레벨)"
              f" · 문구로 읽은 레벨 {len(known) - 1}개 (없는 레벨 {[level for level in range(1, MAX_LEVEL + 1) if level not in known]})")
    return built


def build(name, records, bank, raw, alias):
    full = max((view(record)[1] for record in records), key=len)  # 코어를 전부 연 기록의 구성을 기준으로 삼습니다
    idle = set(HEXA.get("idle", {}).get(name, []))  # 딜이 없어 랭커도 안 올리는 코어는 만렙 판정에서 뺍니다
    limit = sum(core["hexa_core_name"] not in idle for core in full) * MAX_LEVEL - HEXA["rule"]["max_gap"]
    top = [record for record in records if level_sum(view(record)[1], idle) >= limit]
    find = matcher(full, alias)
    shares, loose = collections.defaultdict(list), collections.Counter()
    for record in top:
        total, row = record["result"]["total_damage"], collections.Counter()
        for stat in record["result"]["skill_statistic"]:
            target = find(stat["skill_name"])
            row[target] += stat["damage"] / total
            if target is None and stat["damage"] / total >= 0.01:
                loose[stat["skill_name"]] += 1
        for target in {link["hexa_skill_id"] for core in full for link in core["linked_skill"]} | {None}:
            shares[target].append(row[target])
    median = {target: statistics.median(values) for target, values in shares.items()}
    scale = sum(median.values())
    cores, crooked, capped = [], [], []
    for core in full:
        skills = []
        for linked in dict.fromkeys(link["hexa_skill_id"] for link in core["linked_skill"]):  # API 가 같은 연결 스킬을 두 번 주는 코어가 있습니다
            skill = {"name": linked, "share": round(median[linked] / scale, 5)}
            levels = bank.get(skill["name"]) or {}
            if not levels and core["hexa_core_type"] != "강화 코어" and bank.get(core["hexa_core_name"]):  # 문구가 코어 이름 한 줄에 모여 있는 스킬 (예: 초식 여러 개짜리 어센트 스킬)
                levels, skill["text"] = bank[core["hexa_core_name"]], core["hexa_core_name"]
            if core["hexa_core_type"] != "강화 코어" and MAX_LEVEL in levels:
                low = min(levels)
                skill["p30"] = levels[MAX_LEVEL]
                skill["p1"] = round(levels[MAX_LEVEL] - (levels[MAX_LEVEL] - levels[low]) * (MAX_LEVEL - 1) / (MAX_LEVEL - low), 1) if low < MAX_LEVEL else levels[MAX_LEVEL]
                bend = max(abs(value - (skill["p1"] + (skill["p30"] - skill["p1"]) * (level - 1) / (MAX_LEVEL - 1))) / skill["p30"] for level, value in levels.items())
                if bend > 0.02:
                    crooked.append(f"{skill['name']} {bend * 100:.1f}%")
                base = bank.get(skill["name"].removesuffix(" VI")) if core["hexa_core_type"] in ("마스터리 코어", "공용 코어") and skill["name"].endswith(" VI") else None
                if base:
                    # 원본 문구가 타격 구성이 달라 1레벨보다 크게 읽히면 비교할 수 없으니 1레벨 값으로 둡니다 (그 스킬의 0→1 이득을 0으로 보는 보수적 가정)
                    skill["p0"] = min(base[max(base)], skill["p1"])
                    if base[max(base)] > skill["p1"]:
                        capped.append(skill["name"])
            if skill["name"] == "솔 헤카테":  # 본체 문구는 API 에 0%로 내려옵니다: hexa.toml [hecate] 의 직업별 식, 없으면 [hecate_measured] 의 역산값
                formula, ratio = HEXA.get("hecate", {}).get(name), HEXA.get("hecate_measured", {}).get(name)
                if formula:
                    skill["p1"], skill["p30"] = formula[0] + formula[1], formula[0] + MAX_LEVEL * formula[1]
                elif ratio:
                    skill["p1"], skill["p30"] = round(100 * ratio, 1), 100
            skills.append(skill)
        cores.append({"name": core["hexa_core_name"], "type": core["hexa_core_type"], "skills": skills})
    third = [core["name"] for core in cores if core["type"] == "스킬 코어"][2:3]
    data = {"records": len(top), "periods": sorted({record["replay"]["period_no"] for record in top}), "cores": cores, "third": third[0] if third else None}
    print(f"\n== {name}: 기록 {len(records)}개 (헥사 만렙 {len(top)}개, 기간 {data['periods']}), 코어 {len(cores)}개, 세 번째 스킬 코어 {data['third']}")
    print(f"   코어에 잡힌 딜 {(1 - median[None] / scale) * 100:.1f}% · 안 잡힌 스킬(1% 이상, 기록 수): {dict(loose.most_common(6))}")
    unread = [skill["name"] for core in cores if core["type"] != "강화 코어" for skill in core["skills"] if "p30" not in skill and skill["share"] > 0]
    print(f"   문구를 못 읽은 연결 스킬(딜 있음): {unread}")
    print(f"   직선에서 2% 넘게 벗어난 스킬: {crooked or '없음'} · 0레벨 값을 1레벨 값으로 둔 스킬: {capped or '없음'}")
    passives, loose = passives_of(raw, cores, find)
    linked = {skill["name"] for core in cores for skill in core["skills"]}
    loose |= {target for config in HEXA.get("effect", {}).get(name, []) if config["targets"] != "*" for target in config["targets"]} - linked  # 예: 아크 다가오는 죽음
    shares = {stat: round(statistics.median(sum(row["damage"] for row in record["result"]["skill_statistic"] if row["skill_name"] == stat)
                                            / record["result"]["total_damage"] for record in top) / scale, 5) for stat in sorted(loose)}
    data["effects"] = effects_of(name, raw, cores, {stat for stat, share in shares.items() if share}) + [effect for effect in passives if shares.get(effect["targets"][0], 1)]
    if any(shares.values()):
        data["loose"] = {stat: share for stat, share in shares.items() if share}
        print(f"   연결 스킬이 아닌 효과 대상: {data['loose']}")
    check(records, limit, find, data, idle)
    return data


def level_sum(cores, idle):
    return sum(core["hexa_core_level"] for core in cores if core["hexa_core_name"] not in idle)


def check(records, limit, find, data, idle):
    by_name = {core["name"]: core for core in data["cores"]}
    owner = {skill["name"]: core["name"] for core in data["cores"] for skill in core["skills"]}
    rows = []
    for record in records:
        stats, cores, skills = view(record)
        ratios = {}
        for core in cores:
            fn = core_ratio(by_name[core["hexa_core_name"]], core["hexa_core_level"], skills) if core["hexa_core_name"] in by_name else None
            ratios[core["hexa_core_name"]] = fn(core["hexa_core_level"]) if fn else 1.0
        levels = {core["hexa_core_name"]: core["hexa_core_level"] for core in cores}
        scales = [(effect, effect_scale(effect, levels.get(effect["core"], 0), skills.get(effect["text"]))(levels.get(effect["core"], 0))) for effect in data["effects"] if not effect.get("stat")]  # 스탯 버프는 기록의 스탯으로 환산하지 않아 검증에서 뺍니다
        restored = 0.0
        for stat in record["result"]["skill_statistic"]:
            target = find(stat["skill_name"])
            factor = ratios.get(owner.get(target)) or 1.0
            for effect, scale in scales:
                if affects(effect, target or stat["skill_name"]):
                    factor *= scale
            restored += stat["damage"] / factor
        try:
            constant = record["result"]["total_dps"] / float(stats["전투력"]) / max(0.01, 1 - DUMMY_DEFENSE * (1 - float(stats["방어율 무시"]) / 100))
        except (KeyError, ValueError):
            continue
        rows.append((level_sum(cores, idle), constant, record["result"]["total_damage"] / restored, record["replay"]["period_no"]))
    for period in sorted({row[3] for row in rows}):
        group = [row for row in rows if row[3] == period]
        top = [row[1] for row in group if row[0] >= limit]
        low = [row for row in group if row[0] < limit]
        if not top or not low:
            print(f"   검증(기간 {period}): 만렙 {len(top)}개 · 만렙 미만 {len(low)}개라 비교하지 못함")
            continue
        base = statistics.median(top)
        plain = statistics.median(abs(row[1] / base - 1) for row in low)
        fixed = sorted(abs(row[1] / row[2] / base - 1) for row in low)
        print(f"   검증(기간 {period}): 만렙 {len(top)}개 상수 {base:.0f} · 만렙 미만 {len(low)}개 (코어 합 {min(r[0] for r in low)}~{max(r[0] for r in low)}, 배율 {min(r[2] for r in low):.2f}~{max(r[2] for r in low):.2f})"
              f" 오차 중앙값 헥사 무시 {plain * 100:.1f}% → 반영 {statistics.median(fixed) * 100:.1f}% (90% 지점 {fixed[int(len(fixed) * 0.9)] * 100:.1f}%)")


def main():
    folders = [arg for arg in sys.argv[1:] if not arg.startswith("--") and arg != sys.argv[sys.argv.index("--classes") + 1]]
    classes = re.split(r",(?![^(]*\))", sys.argv[sys.argv.index("--classes") + 1])  # 괄호 안의 쉼표는 이름의 일부: 아크메이지(불,독)
    records, texts, raws, boosts = load(folders, classes)
    wrong = {level: values for level, values in sorted(boosts.items()) if values != {HEXA["boost"][level]}}
    print(f"강화 코어 문구 {len(boosts)}개 레벨 확인 (빠진 레벨 {[level for level in range(1, MAX_LEVEL + 1) if level not in boosts]}) · hexa.toml boost 와 다른 레벨: {wrong or '없음'}")
    built = {}
    for name in classes:
        data = build(name, records[name], texts[name], raws[name], HEXA.get("alias", {}).get(name, {})) if records[name] else None
        if name in HEXA["rule"].get("exclude", []):
            print(f"   → {name}: hexa.toml [rule] exclude 에 있어 뺍니다")
        elif data and data["records"] >= HEXA["rule"]["min_records"]:
            built[name] = data
        else:
            print(f"   → {name}: 헥사 만렙 기록이 {HEXA['rule']['min_records']}개보다 적어 뺍니다")
    if "--write" in sys.argv:
        path = ROOT / "app" / "data" / "hexa_classes.json"
        path.write_text(json.dumps({"built": dt.date.today().isoformat(), "classes": built}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"\n{path} 에 직업 {len(built)}개를 썼습니다")


if __name__ == "__main__":
    main()
