"""헥사 코어 강화 순서 추천.

연무장 실측(헥사 만렙 랭커의 스킬별 딜 비중, app/data/hexa_classes.json)에 스킬 문구의 레벨별 수치를 곱해
'어느 코어를 올리면 조각 1개당 딜이 가장 많이 오르는지'를 고릅니다.
스킬 순서 시뮬레이터가 아닙니다: 비중은 실측 중앙값이고, 레벨이 바뀌면 그 스킬의 배수만 달라진다고 봅니다.
다른 스킬의 딜을 올리는 코어(복제 딜·최종 데미지 패시브·시한 버프·"○○ 데미지 N%p 증가" 패시브)는 대상 스킬에 곱하는 배수로 계산합니다 (effect_scale).
"""
import json
import re

from app.scoring_config import DATA_DIR, ConfigError, load_toml

MAX_LEVEL = 30
# "330%의 데미지로 2번" · (4차 문구) "150%의 데미지로 최대 4명의 적을 2번"
_HIT = re.compile(r"(\d+(?:\.\d+)?)%의? 데미지로 (?:최대 \d+명의 적을 )?(\d+)번")
# 타수 없이 적힌 문구: "발당 575%의 데미지" · "520% 데미지의 표창 3개" · "695%의 추가타"
_SINGLE = re.compile(r"(\d+(?:\.\d+)?)%의? (?:데미지|추가타)")
_ALL_CLASS_COMMON = ("솔 야누스", "솔 헤카테")  # 그 밖의 공용 코어는 직업군 공용 코어(시그너스 팔랑크스 VI 등)이고 비용표가 다릅니다


def power(text) -> float:
    """스킬 문구의 '데미지 N% × M번' 합. 같은 스킬의 레벨 간 비율에만 씁니다 (구성 타수의 실제 사용 비율은 모릅니다)."""
    hits = _HIT.findall(text or "")
    if not hits:  # 타수가 적힌 타격이 하나도 없을 때만 데미지%의 합을 씁니다
        return sum(map(float, _SINGLE.findall(text or "")))
    return sum(float(damage) * int(count) for damage, count in hits)


def _load():
    config = load_toml(DATA_DIR / "hexa.toml")
    for kind, (fragments, erda) in config["totals"].items():
        cost = config["cost"][kind]
        if (len(cost["fragments"]), sum(cost["fragments"]), len(cost["erda"]), sum(cost["erda"])) != (MAX_LEVEL, fragments, MAX_LEVEL, erda):
            raise ConfigError(f"hexa.toml: '{kind}' 비용표의 합계가 totals 와 다릅니다")
    if len(config["boost"]) != MAX_LEVEL + 1:
        raise ConfigError("hexa.toml: boost 는 0~30레벨 31칸이어야 합니다")
    return config, json.loads((DATA_DIR / "hexa_classes.json").read_text(encoding="utf-8"))


HEXA, HEXA_CLASSES = _load()


def cost_kind(core: dict, third: str | None) -> str:
    """코어가 쓰는 비용표 이름"""
    if core["type"] == "스킬 코어":
        return "third" if core["name"] == third else "스킬 코어"
    if core["type"] == "공용 코어":
        return "공용 코어" if core["name"] in _ALL_CLASS_COMMON else "직업군 공용 코어"
    return core["type"]


def skill_ratio(skill: dict, level: int, own: dict | None = None):
    """연결 스킬 하나의 '30레벨 대비 딜 비율'을 레벨로 구하는 함수. 읽을 수 없는 스킬은 None

    본인 문구(own = /character/skill 의 한 줄)가 있으면 현재·다음 레벨은 그 값을 그대로 쓰고,
    그 밖의 레벨은 30레벨 값까지 직선으로 잇습니다 (수집한 문구에서 레벨별 수치는 직선이었습니다: build.py 가 검사).
    """
    top = skill.get("p30")
    if not top:
        return None
    first = skill.get("p1", top)

    def line(target):
        return first + (top - first) * (target - 1) / (MAX_LEVEL - 1)

    usable = own if own and int(own.get("skill_level") or 0) == level else None
    now = (power(usable.get("skill_effect")) if usable else 0) or (line(level) if level else skill.get("p0", 0.0))
    following = power(usable.get("skill_effect_next")) if usable else 0

    def ratio(target):
        if target == level:
            return now / top
        if target == level + 1 and following:
            return following / top
        if not level:
            return line(target) / top
        return (now + (top - now) * (target - level) / (MAX_LEVEL - level)) / top
    return ratio


def core_ratio(core: dict, level: int, texts: dict):
    """코어 하나의 '30레벨 대비 딜 비율' 함수. 강화 코어는 공통 표, 나머지는 연결 스킬의 비중 가중 평균입니다."""
    if core["type"] == "강화 코어":
        boost = HEXA["boost"]
        return lambda target: (100 + boost[target]) / (100 + boost[MAX_LEVEL])
    unlock = HEXA["unlock"]
    # flat = 다른 코어의 "%p" 패시브가 이 스킬에 더해 주는 몫(자기 30레벨 수치 대비). 코어 레벨과 무관하게 더해지므로 그만큼 덜 깎입니다
    parts = [(skill["share"], lambda target, ratio=ratio, flat=skill.get("flat", 0.0): (ratio(target) + flat) / (1 + flat)) for skill in core["skills"]
             if skill["name"] not in unlock and (ratio := skill_ratio(skill, level, texts.get(skill.get("text") or skill["name"])))]
    if not parts:
        return None
    # 문구를 못 읽은 연결 스킬(예: 값이 0으로 내려오는 솔 헤카테 본체)은 같은 코어의 읽은 스킬과 같은 비율로 자란다고 봅니다.
    known = sum(share for share, _ in parts)
    weights = [(share if known else 1, ratio) for share, ratio in parts]  # 비중이 전부 0이면(보스전에서 안 쓰는 코어) 똑같이 나눕니다
    weight = sum(w for w, _ in weights)
    # 코어가 정해진 레벨이 돼야 생기는 스킬(예: 30레벨의 플레게톤)의 비중은 그 전 레벨에서 뺍니다
    total = sum(skill["share"] for skill in core["skills"])
    locked = [(skill["share"] / total, unlock[skill["name"]]) for skill in core["skills"] if total and skill["name"] in unlock]
    return lambda target: sum(w * ratio(target) for w, ratio in weights) / weight * (1 - sum(part for part, at in locked if target < at))


def bonus_tables(data: dict) -> dict:
    """코어 이름 → 10·20·30레벨 추가 효과 표 (hexa.toml [bonus]). 스킬 코어는 순서로 나눕니다: 첫째 = 오리진, 둘째 = 어센트"""
    bonus = HEXA["bonus"]
    skill_cores = [core["name"] for core in data["cores"] if core["type"] == "스킬 코어"]
    return {**dict(zip(skill_cores, (bonus["오리진"], bonus["어센트"]))), "솔 헤카테": bonus["솔 헤카테"]}


def bonus_scale(table: list, remaining: float, damage: float, defense: float):
    """10·20·30레벨 추가 효과가 그 코어의 딜에 곱하는 배수(30레벨 = 1)를 레벨로 구하는 함수.

    그 스킬의 방무는 먼저 더해 캐릭터의 남은 방어율에 한 번 곱하고, 보공은 캐릭터의 데미지 + 보공에 더합니다.
    remaining = 캐릭터의 남은 방어율 비율(1 − 방무), damage = 데미지 + 보스 데미지(%), defense = 보스 방어율(배: 380% 면 3.8)
    """
    def strength(target):
        ied = min(100, sum(row[1] for row in table if row[0] <= target))
        return max(0.0, 1 - defense * remaining * (1 - ied / 100)) * (100 + damage + sum(row[2] for row in table if row[0] <= target))
    top = strength(MAX_LEVEL)
    return lambda target: strength(target) / top if top else 1.0


def product(first, second):
    return lambda target: first(target) * second(target)


def effect_scale(effect: dict, level: int, own: dict | None = None, convert=None):
    """효과 하나가 대상 스킬의 딜에 곱하는 배수(30레벨 = 1)를 레벨로 구하는 함수.

    대상 스킬의 딜 ∝ base + uptime × 값(레벨). 값은 본인 문구(own)에 있는 현재·다음 레벨은 그대로 쓰고, 나머지는 수집한 레벨별 표입니다.
    pattern 이 없는 효과(build.py 가 문구에서 찾은 "%p" 패시브: 대상 한 개에 값이 여러 개라 평균을 씁니다)는 표만 씁니다.
    stat 이 있는 효과(스탯 버프: 공격력 · 보스 데미지 · 크리티컬 데미지 · AP 능력치 %)는 값을 convert(stat, 값) = 최종 데미지 %로 바꿔 씁니다.
    """
    known = {}
    if own and effect.get("pattern") and int(own.get("skill_level") or 0) == level:
        for at, text in ((level, own.get("skill_effect")), (level + 1, own.get("skill_effect_next"))):
            if found := re.search(effect["pattern"], text or ""):
                known[at] = float(found[1])

    def strength(target):
        amount = known.get(target, effect["values"][min(target, MAX_LEVEL)])
        return effect["base"] + effect["uptime"] * (convert(effect["stat"], amount) if effect.get("stat") else amount)
    return lambda target: strength(target) / strength(MAX_LEVEL)


def affects(effect: dict, skill: str | None) -> bool:
    """효과가 이 스킬(연결 스킬 또는 loose 의 통계 이름)에 걸리는가. skill 이 None 이면 그 밖의 딜"""
    return effect["targets"] == "*" or skill in effect["targets"]


def plan(char_class: str, hexa_core: dict | None, hexa_skill: dict | None, combat: dict | None = None, convert=None) -> dict | None:
    """헥사 강화 추천: '조각당 딜 증가'가 가장 큰 강화를 하나 고르고, 그만큼 올린 상태에서 다시 고르기를 되풀이한 순서.

    그래서 한 번 나온 코어도 그 뒤 강화의 효율이 좋으면 다시 나옵니다. 같은 코어가 잇달아 뽑히면 한 줄로 합칩니다.
    순서는 올릴 것이 없을 때까지 전부 돌려주고, 몇 줄을 보여줄지는 화면이 정합니다.
    조회에 실패했거나 헥사 코어가 없으면(6차 전직 전) None, 실측이 부족한 직업이면 {"supported": False}
    combat = 캐릭터의 {"remaining", "damage", "defense"} (bonus_scale 의 인자). 주면 10·20·30레벨 추가 효과를 그 스탯으로 계산하고, 없으면 넣지 않습니다.
    """
    data = HEXA_CLASSES["classes"].get(char_class)
    if data is None:
        return {"supported": False}
    if hexa_core is None or hexa_skill is None:
        return None
    levels = {core.get("hexa_core_name"): int(core.get("hexa_core_level") or 0) for core in hexa_core.get("character_hexa_core_equipment") or []}
    if not levels:  # 6차 전직 전: 올릴 코어가 없으니 카드를 숨깁니다
        return None
    texts = {skill.get("skill_name"): skill for skill in hexa_skill.get("character_skill") or []}
    cores, skipped = [], []
    bonuses = bonus_tables(data) if combat else {}
    for core in data["cores"]:
        level = min(MAX_LEVEL, levels.get(core["name"], 0))
        share = sum(skill["share"] for skill in core["skills"])
        ratio = core_ratio(core, level, texts)
        if ratio and core["name"] in bonuses:
            ratio = product(ratio, bonus_scale(bonuses[core["name"]], **combat))
        if level < MAX_LEVEL and core["name"] in HEXA["uncounted"]:  # 딜을 올리지만 계산하지 못하는 버프 코어
            skipped.append({"core": core["name"], "reason": HEXA["uncounted"][core["name"]]})
        elif share and level < MAX_LEVEL and ratio is None:  # 딜이 없는 코어(솔 야누스 등)는 알릴 것도 없습니다
            skipped.append({"core": core["name"], "reason": "스킬 문구를 읽지 못함"})
        cores.append((core, level, share, ratio or (lambda target: 1.0), HEXA["cost"][cost_kind(core, data.get("third"))]))
    now = {core["name"]: level for core, level, _, _, _ in cores}
    # 스탯 버프 효과는 캐릭터 스탯으로 최종 데미지를 구하는 convert 가 있어야 계산합니다 (없으면 그 코어를 계산에서 뺀 코어로 알립니다)
    effects = [(effect, effect_scale(effect, now[effect["core"]], texts.get(effect["text"]), convert))
               for effect in data.get("effects", []) if convert or not effect.get("stat")]
    for name in dict.fromkeys(effect["core"] for effect in data.get("effects", []) if effect.get("stat") and not convert and now[effect["core"]] < MAX_LEVEL):
        skipped.append({"core": name, "reason": "스탯 버프: 캐릭터 스탯을 읽지 못함"})
    loose = data.get("loose", {})
    # 강화 순서를 만렙까지 따라가며 수천 번 다시 세므로, 딜을 조각으로 나누고 레벨별 값을 표로 만들어 둡니다.
    # 조각 = (딜 비중, 그 딜이 속한 코어 또는 None, 걸리는 효과들의 (효과를 가진 코어, 레벨별 배수 표))
    ratios = {core["name"]: [ratio(target) if target >= level else 0.0 for target in range(MAX_LEVEL + 1)] for core, level, _, ratio, _ in cores}
    scales = [(effect, (effect["core"], [fn(target) for target in range(MAX_LEVEL + 1)])) for effect, fn in effects]

    def piece(share, owner, skill):
        return share, owner, [scale for effect, scale in scales if affects(effect, skill)]
    # 코어에 안 잡힌 딜 가운데 효과의 대상인 스킬(loose: 4차 파이널 어택 등)은 그 효과를, 나머지(1 − 비중 합)는 전체에 걸리는 효과만 받습니다
    pieces = [piece(1 - sum(share for _, _, share, _, _ in cores) - sum(loose.values()), None, None)]
    pieces += [piece(share, None, name) for name, share in loose.items()]
    pieces += [piece(skill["share"], core["name"], skill["name"]) for core, _, _, _, _ in cores for skill in core["skills"] if skill["share"]]
    touched = {name: [part for part in pieces if part[1] == name or any(owner == name for owner, _ in part[2])] for name in now}  # 코어를 올리면 바뀌는 조각

    def value(part, changed=None, target=0):
        """헥사 만렙을 1로 본 딜에서 이 조각의 몫. changed 코어만 target 레벨로 바꿔 볼 수 있습니다."""
        share, owner, boosts = part
        for name, table in boosts:
            share *= table[target if name == changed else now[name]]
        return share * ratios[owner][target if owner == changed else now[owner]] if owner else share

    # 본인 스킬 조회에 있는 첫 연결 스킬의 아이콘 (아직 열지 않은 코어는 없습니다)
    icons = {core["name"]: next((icon for skill in core["skills"] for key in (skill["name"], skill.get("text"))
                                 if (icon := (texts.get(key) or {}).get("skill_icon"))), None) for core, _, _, _, _ in cores}
    multiplier = current = sum(map(value, pieces))
    rows, spent, spent_erda = [], 0, 0
    info = {core["name"]: (core["type"], cost) for core, _, _, _, cost in cores}
    shared = {name: {id(part) for part in touched[name]} for name in now}
    linked = {name: [other for other in now if shared[name] & shared[other]] for name in now}  # 이 코어를 올리면 값이 달라지는 코어
    candidates = {}

    def candidate(name):
        """이 코어를 조각당 효율이 가장 높은 목표 레벨까지 올리는 길: [(레벨, 늘어나는 딜, 조각), …]. 올릴 게 없으면 None.
        다음 1레벨만 보면 9·19·29레벨의 코어가 비싼 한 칸에 막혀, 그 너머의 싼 레벨이 더 못한 강화 뒤로 밀립니다."""
        level, parts, fragments, steps, best = now[name], touched[name], 0, [], None
        before = sum(map(value, parts))
        for target in range(level + 1, MAX_LEVEL + 1):
            fragments += info[name][1]["fragments"][target - 1]
            steps.append((target, sum(value(part, name, target) for part in parts) - before, fragments))
            if steps[-1][1] > 1e-12 and (best is None or steps[-1][1] / fragments > steps[best][1] / steps[best][2]):
                best = len(steps) - 1
        return None if best is None else steps[:best + 1]
    while True:
        for name in now:
            if name not in candidates:  # 방금 올린 코어와 딜이 엮인 코어만 다시 구합니다
                candidates[name] = candidate(name)
        name = max((name for name in now if candidates[name]), key=lambda name: candidates[name][-1][1] / candidates[name][-1][2], default=None)
        if name is None:
            break
        steps, level, (kind, cost) = candidates[name], now[name], info[name]
        target, gained, fragments = steps[-1]
        best = {"core": name, "type": kind, "level": level, "to": target, "gain": gained / current,
                "fragments": fragments, "erda": sum(cost["erda"][level:target]), "icon": icons[name]}
        # 레벨마다 [도달 레벨, 누적 조각, 누적 솔 에르다, 누적 최종뎀 증가(%)]. levels = 한 레벨씩: 조각 투자 계획이 조각이 모자라면 중간 레벨에서 멈춥니다.
        # points = 고른 강화 한 번씩(마지막 레벨): 스펙업 추천(app.js hexaActions)이 장비 강화와 효율을 견주는 단위입니다
        levels = [[to, spent + used, spent_erda + sum(cost["erda"][level:to]), round(((current + delta) / multiplier - 1) * 100, 4)] for to, delta, used in steps]
        now[name] = target  # 그만큼 올린 상태에서 다음 강화를 고릅니다
        current = sum(map(value, pieces))
        spent, spent_erda = spent + best["fragments"], spent_erda + best["erda"]
        for other in linked[name]:
            candidates.pop(other, None)
        if rows and rows[-1]["core"] == name:  # 같은 코어가 잇달아 뽑히면 한 줄로
            last = rows[-1]
            last.update(to=target, gain=(1 + last["gain"]) * (1 + best["gain"]) - 1,
                        fragments=last["fragments"] + best["fragments"], erda=last["erda"] + best["erda"])
            last["points"].append(levels[-1])
            last["levels"] += levels
        else:
            rows.append({**best, "points": [levels[-1]], "levels": levels})
    for row in rows:
        row["fragments_total"] = row["points"][-1][1]  # 이 줄까지 드는 조각 (전체 순서 화면용)
        row["per_100"] = round(row["gain"] / row["fragments"] * 10000, 3)  # 조각 100개당 딜 증가(%)
        row["gain"] = round(row["gain"] * 100, 3)
    # 코어별 현재 상태(시험 화면용): 딜 비중(%)과 30레벨 대비 현재 수치(%). 만렙이라 순서에 안 나오는 코어도 여기에는 있습니다
    table = [{"core": core["name"], "type": core["type"], "level": level, "share": round(share * 100, 2), "now": round(ratio(level) * 100, 1),
              "icon": icons[core["name"]]}
             for core, level, share, ratio, _ in cores]
    return {"supported": True, "multiplier": round(multiplier, 4), "cores": rows, "skipped": skipped, "table": table,
            "records": data["records"], "periods": data["periods"], "built": HEXA_CLASSES["built"]}
