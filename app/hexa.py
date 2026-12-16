"""헥사 코어 강화 순서 추천.

연무장 실측(헥사 만렙 랭커의 스킬별 딜 비중, app/data/hexa_classes.json)에 스킬 문구의 레벨별 수치를 곱해
'어느 코어를 올리면 조각 1개당 딜이 가장 많이 오르는지'를 고릅니다.
스킬 순서 시뮬레이터가 아닙니다: 비중은 실측 중앙값이고, 레벨이 바뀌면 그 스킬의 배수만 달라진다고 봅니다.
"""
import json
import re

from app.scoring_config import DATA_DIR, ConfigError, load_toml

MAX_LEVEL = 30
# "330%의 데미지로 2번" · (4차 문구) "150%의 데미지로 최대 4명의 적을 2번"
_HIT = re.compile(r"(\d+(?:\.\d+)?)%의? 데미지로 (?:최대 \d+명의 적을 )?(\d+)번")
_COSTED_COMMON = ("솔 야누스", "솔 헤카테")  # 그 밖의 공용 코어(직업군 공용)는 비용표를 확인하지 못했습니다


def power(text) -> float:
    """스킬 문구의 '데미지 N% × M번' 합. 같은 스킬의 레벨 간 비율에만 씁니다 (구성 타수의 실제 사용 비율은 모릅니다)."""
    return sum(float(damage) * int(hits) for damage, hits in _HIT.findall(text or ""))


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


def cost_kind(core: dict, third: str | None) -> str | None:
    """코어가 쓰는 비용표 이름. 비용을 모르는 코어는 None"""
    if core["type"] == "스킬 코어":
        return "third" if core["name"] == third else "스킬 코어"
    if core["type"] == "공용 코어":
        return "공용 코어" if core["name"] in _COSTED_COMMON else None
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
    parts = [(skill["share"], ratio) for skill in core["skills"]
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


def plan(char_class: str, hexa_core: dict | None, hexa_skill: dict | None) -> dict | None:
    """헥사 강화 추천: 코어마다 다음 강화의 '조각당 딜 증가'를 구해 높은 순으로 줄 세웁니다.

    조회에 실패했거나 헥사 코어가 없으면(6차 전직 전) None, 실측이 부족한 직업이면 {"supported": False}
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
    for core in data["cores"]:
        level = min(MAX_LEVEL, levels.get(core["name"], 0))
        share = sum(skill["share"] for skill in core["skills"])
        ratio, kind = core_ratio(core, level, texts), cost_kind(core, data.get("third"))
        if share and level < MAX_LEVEL and (ratio is None or kind is None):  # 딜이 없는 코어(솔 야누스 등)는 알릴 것도 없습니다
            skipped.append({"core": core["name"], "reason": "스킬 문구를 읽지 못함" if ratio is None else "강화 비용 미확인"})
        cores.append((core, level, share, ratio or (lambda target: 1.0), HEXA["cost"][kind] if kind and ratio else None))
    # 헥사 만렙을 1로 본 현재 딜. 코어에 안 잡힌 딜(1 − 비중 합)은 헥사와 무관하다고 봅니다.
    current = 1 - sum(share for _, _, share, _, _ in cores) + sum(share * ratio(level) for _, level, share, ratio, _ in cores)
    rows = []
    for core, level, share, ratio, cost in cores:
        if level >= MAX_LEVEL or cost is None:
            continue
        best = None
        # 다음 1레벨과, 수치·비용이 한꺼번에 뛰는 다음 10의 배수 중 조각당 효율이 높은 쪽을 권합니다
        for target in sorted({level + 1, min(MAX_LEVEL, (level // 10 + 1) * 10)}):
            gain = share * (ratio(target) - ratio(level)) / current
            fragments = sum(cost["fragments"][level:target])
            if gain > 0 and (best is None or gain / fragments > best["gain"] / best["fragments"]):
                best = {"core": core["name"], "type": core["type"], "level": level, "to": target, "gain": gain,
                        "fragments": fragments, "erda": sum(cost["erda"][level:target])}
        if best:
            rows.append(best)
    rows.sort(key=lambda row: row["gain"] / row["fragments"], reverse=True)
    for row in rows:
        row["per_100"] = round(row["gain"] / row["fragments"] * 10000, 3)  # 조각 100개당 딜 증가(%)
        row["gain"] = round(row["gain"] * 100, 3)
    # 코어별 현재 상태(시험 화면용): 딜 비중(%)과 30레벨 대비 현재 수치(%)
    table = [{"core": core["name"], "type": core["type"], "level": level, "share": round(share * 100, 2), "now": round(ratio(level) * 100, 1)}
             for core, level, share, ratio, _ in cores]
    return {"supported": True, "multiplier": round(current, 4), "cores": rows, "skipped": skipped, "table": table,
            "records": data["records"], "periods": data["periods"], "built": HEXA_CLASSES["built"]}
