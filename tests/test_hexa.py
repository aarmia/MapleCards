import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import hexa

# 마스터리 코어 M(딜 비중 50%, 문구 수치 1레벨 100 → 30레벨 390)과 강화 코어 E(비중 20%). 나머지 30%는 헥사와 무관한 딜.
CLASSES = {"built": "2026-12-15", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
    {"name": "M", "type": "마스터리 코어", "skills": [{"name": "m VI", "share": 0.5, "p1": 100, "p30": 390}]},
    {"name": "E", "type": "강화 코어", "skills": [{"name": "e 강화", "share": 0.2}]},
]}}}
LEVELS = {"character_hexa_core_equipment": [{"hexa_core_name": "M", "hexa_core_level": 10}, {"hexa_core_name": "E", "hexa_core_level": 9}]}


class HexaPlanTests(unittest.TestCase):
    def test_order_picks_the_best_gain_per_fragment_step_by_step(self):
        with patch.object(hexa, "HEXA_CLASSES", CLASSES):
            result = hexa.plan("시험", LEVELS, {"character_skill": []})
        # 현재 딜 = 0.3 + 0.5 × 190/390 + 0.2 × 119/160
        self.assertEqual(result["multiplier"], 0.6923)
        # M 이 매번 조각당 효율이 가장 높아 잇달아 뽑히고 한 줄로 합쳐집니다: 0.5 × 200/390 ÷ 0.6923 = 37.035%
        # 그 뒤 E 9→30 은 M 을 다 올린 상태 기준: 0.2 × 41/160 ÷ (0.6923 + 0.2564) = 5.402%
        self.assertEqual([(row["core"], row["level"], row["to"], row["fragments"], row["erda"], row["gain"]) for row in result["cores"]],
                         [("M", 10, 30, 1910, 65, 37.035), ("E", 9, 30, 3020, 104, 5.402)])
        self.assertEqual([row["fragments_total"] for row in result["cores"]], [1910, 4930])  # 전체 순서 화면의 누적 조각
        # 강화 한 번마다의 누적 값: M 10→11 은 조각 40개 · 솔 에르다 2개 · 0.5 × 10/390 ÷ 0.6923 = 1.8518%
        self.assertEqual((result["cores"][0]["points"][0], result["cores"][1]["points"][-1][:3]), ([11, 40, 2, 1.8518], [30, 4930, 169]))
        # 시험 화면의 코어별 표: 딜 비중 50%, 30레벨 대비 190/390
        self.assertEqual(result["table"][0], {"core": "M", "type": "마스터리 코어", "level": 10, "share": 50.0, "now": 48.7, "icon": None})

    def test_own_skill_text_replaces_the_estimate(self):
        skill = {"skill_name": "m VI", "skill_level": 10, "skill_effect": "200%의 데미지로 1번 공격", "skill_effect_next": "215%의 데미지로 1번 공격", "skill_icon": "m.png"}
        with patch.object(hexa, "HEXA_CLASSES", CLASSES):
            result = hexa.plan("시험", LEVELS, {"character_skill": [skill]})
            self.assertEqual(hexa.plan("없는 직업", LEVELS, {}), {"supported": False})
            self.assertIsNone(hexa.plan("시험", None, None))
            self.assertIsNone(hexa.plan("시험", {"character_hexa_core_equipment": []}, {}))  # 6차 전직 전
        # 본인 문구의 현재 값 200: 딜 = 0.3 + 0.5 × 200/390 + 0.2 × 119/160. 다음 레벨은 문구의 215
        self.assertEqual((result["multiplier"], hexa.skill_ratio(CLASSES["classes"]["시험"]["cores"][0]["skills"][0], 10, skill)(11)), (0.7052, 215 / 390))
        # 레벨당 오르는 폭이 9.5로 줄어, M 29→30(조각 250개)이 E 9→10(조각 150개)보다 밀렸다가 그 뒤에 다시 나옵니다
        self.assertEqual([(row["core"], row["level"], row["to"], row["icon"]) for row in result["cores"]],
                         [("M", 10, 29, "m.png"), ("E", 9, 10, None), ("M", 29, 30, "m.png"), ("E", 10, 30, None)])

    def test_skill_unlocked_at_30_counts_only_there(self):
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "솔 헤카테", "type": "공용 코어", "skills": [{"name": "b", "share": 0.08, "p1": 100, "p30": 390}, {"name": "솔 헤카테 : 플레게톤", "share": 0.02}]},
        ]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "솔 헤카테", "hexa_core_level": 29}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            result = hexa.plan("시험", levels, {"character_skill": []})
        # 29레벨 딜 = 0.9 + 0.08 × 380/390 (플레게톤 0.02 는 아직 없음) = 0.97795, 30레벨이 되면 1
        self.assertEqual((result["multiplier"], result["cores"][0]["to"], result["cores"][0]["gain"]), (0.9779, 30, 2.255))

    def test_buff_core_is_valued_by_the_skills_it_boosts(self):
        # B 는 자기 딜이 없고 "m VI" 의 최종 데미지를 레벨당 1% 올립니다. M 은 만렙.
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "M", "type": "마스터리 코어", "skills": [{"name": "m VI", "share": 0.5, "p1": 100, "p30": 390}]},
            {"name": "B", "type": "강화 코어", "skills": [{"name": "b 강화", "share": 0.0}]},
            {"name": "판테온 VI", "type": "공용 코어", "skills": [{"name": "판테온 VI", "share": 0.0, "p1": 100, "p30": 390}]},
        ], "effects": [{"core": "B", "text": "b 강화", "pattern": r"m 의 최종 데미지 (\d+)%", "base": 100, "uptime": 1, "targets": ["m VI"],
                        "values": [float(level) for level in range(31)]}]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "M", "hexa_core_level": 30}, {"hexa_core_name": "B", "hexa_core_level": 10},
                                                    {"hexa_core_name": "판테온 VI", "hexa_core_level": 30}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            result = hexa.plan("시험", levels, {"character_skill": []})
        own = {"skill_name": "b 강화", "skill_level": 10, "skill_effect": "m 의 최종 데미지 10%", "skill_effect_next": "m 의 최종 데미지 13%"}
        # 현재 딜 = 0.5 + 0.5 × 110/130 = 0.9231. B 10→30 이면 1 이 됩니다: 8.333%, 조각 2870개
        self.assertEqual((result["multiplier"], [(row["core"], row["to"], row["gain"], row["fragments"]) for row in result["cores"]]), (0.9231, [("B", 30, 8.333, 2870)]))
        # 본인 문구의 다음 레벨 값 13% 를 표(11%)보다 먼저 씁니다
        self.assertEqual(hexa.effect_scale(classes["classes"]["시험"]["effects"][0], 10, own)(11), 113 / 130)
        # 솔 야누스·솔 헤카테가 아닌 공용 코어는 직업군 공용 코어 비용표 (0→1 조각 90개)
        self.assertEqual(hexa.HEXA["cost"][hexa.cost_kind({"type": "공용 코어", "name": "판테온 VI"}, None)]["fragments"][0], 90)

    def test_passive_core_is_valued_by_a_skill_outside_the_cores(self):
        # P 는 자기 딜이 없고, 코어 밖 스킬 "파이널 어택"(비중 20%, 바탕 200%)의 데미지를 레벨당 2%p 올립니다 (문구 패턴 없이 표만).
        # "m VI" 는 다른 패시브가 자기 수치의 절반(flat 0.5)을 더해 주므로 레벨이 낮아도 그만큼 덜 깎입니다.
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "M", "type": "마스터리 코어", "skills": [{"name": "m VI", "share": 0.5, "p1": 100, "p30": 390, "flat": 0.5}]},
            {"name": "P", "type": "마스터리 코어", "skills": [{"name": "p VI", "share": 0.0}]},
        ], "effects": [{"core": "P", "text": "p VI", "base": 200, "uptime": 1, "targets": ["파이널 어택"], "values": [level * 2.0 for level in range(31)]}],
            "loose": {"파이널 어택": 0.2}}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "M", "hexa_core_level": 10}, {"hexa_core_name": "P", "hexa_core_level": 29}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            result = hexa.plan("시험", levels, {"character_skill": []})
        # 현재 딜 = 0.3 + 0.2 × 258/260 + 0.5 × (190/390 + 0.5)/1.5 = 0.8275. M 10→30: 0.1709 ÷ 0.8275 = 20.657%
        # P 29→30 은 그 뒤: 0.2 × 2/260 ÷ (0.8275 + 0.1709) = 0.154%
        self.assertEqual((result["multiplier"], [(row["core"], row["to"], row["gain"]) for row in result["cores"]]), (0.8275, [("M", 30, 20.657), ("P", 30, 0.154)]))

    def test_level_10_20_30_bonuses_use_the_character_stats(self):
        # 오리진(첫째 스킬 코어): 10레벨 방무 20, 20레벨 보공 20, 30레벨 방무 30 + 보공 30. 한 스킬의 값은 더한 뒤 한 번에 적용합니다.
        # 남은 방어율 10% · 데미지 + 보공 300% · 보스 방어율 300%:
        # 9레벨 (1 − 0.3) × 400 = 280 · 10레벨 (1 − 0.24) × 400 = 304 · 20레벨 0.76 × 420 = 319.2 · 30레벨 (1 − 0.15) × 450 = 382.5
        combat = {"remaining": 0.1, "damage": 300, "defense": 3.0}
        scale = hexa.bonus_scale(hexa.HEXA["bonus"]["오리진"], **combat)
        self.assertEqual([round(scale(level) * 382.5, 1) for level in (9, 10, 20, 30)], [280.0, 304.0, 319.2, 382.5])
        # 문구 수치가 레벨과 무관한 스킬 코어 O(비중 40%): 추가 효과가 없으면 올릴 것이 없고, 있으면 10 · 20 · 30레벨만 딜이 오릅니다
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "O", "type": "스킬 코어", "skills": [{"name": "o", "share": 0.4, "p1": 100, "p30": 100}]}]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "O", "hexa_core_level": 9}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            plain = hexa.plan("시험", levels, {"character_skill": []})
            result = hexa.plan("시험", levels, {"character_skill": []}, combat=combat)
        self.assertEqual(plain["cores"], [])
        # 10레벨 다음은 20레벨에서 멈추지 않고 30레벨까지가 조각당 효율이 더 높아 한 번에 권합니다
        self.assertEqual((result["multiplier"], [point[0] for point in result["cores"][0]["points"]]), (round(0.6 + 0.4 * 280 / 382.5, 4), [10, 30]))

    def test_core_just_below_a_costly_level_is_not_postponed(self):
        # A(비중 30%)는 19레벨, B(20%)는 20레벨. A 의 다음 한 칸(19→20, 조각 175개)은 B 20→21(85개)보다 효율이 낮지만
        # 25레벨까지 묶으면(650개) 더 높아 A 를 먼저 권합니다. 이어지는 26~29레벨도 B 보다 나아 한 줄이 됩니다
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "A", "type": "마스터리 코어", "skills": [{"name": "a VI", "share": 0.3, "p1": 100, "p30": 390}]},
            {"name": "B", "type": "마스터리 코어", "skills": [{"name": "b VI", "share": 0.2, "p1": 100, "p30": 390}]}]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "A", "hexa_core_level": 19}, {"hexa_core_name": "B", "hexa_core_level": 20}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            first = hexa.plan("시험", levels, {"character_skill": []})["cores"][0]
        self.assertEqual((first["core"], first["level"], first["to"], first["points"][0][:2]), ("A", 19, 29, [25, 650]))
        self.assertEqual([step[:2] for step in first["levels"][:2]], [[20, 175], [21, 260]])  # 조각 투자 계획은 한 레벨씩 멈출 수 있습니다

    def test_stat_buff_core_is_valued_with_the_character_stats(self):
        # 스탯 버프 코어 B(자기 딜 없음): 보스 데미지 0 → 60%(레벨당 2), 딜의 절반이 버프 구간에 나옵니다. convert = 보스 데미지 N% → 최종 데미지 N ÷ 4 %
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "B", "type": "직업군 공용 코어", "skills": [{"name": "b VI", "share": 0.0}]}],
            "effects": [{"core": "B", "text": "b VI", "base": 100, "uptime": 0.5, "targets": "*", "stat": "boss", "values": [level * 2.0 for level in range(31)]}]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "B", "hexa_core_level": 10}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            plain = hexa.plan("시험", levels, {"character_skill": []})
            result = hexa.plan("시험", levels, {"character_skill": []}, convert=lambda stat, value: value / 4)
        # 10레벨 100 + 0.5 × 5 = 102.5, 30레벨 100 + 0.5 × 15 = 107.5 → 현재 딜 0.9535, 10 → 30레벨 +4.878%
        self.assertEqual((result["multiplier"], [(row["core"], row["to"], row["gain"]) for row in result["cores"]]), (0.9535, [("B", 30, 4.878)]))
        self.assertEqual((plain["cores"], plain["skipped"]), ([], [{"core": "B", "reason": "스탯 버프: 캐릭터 스탯을 읽지 못함"}]))  # 스탯이 없으면 계산에서 뺍니다

    def test_build_reads_each_record_once_and_only_post_patch_texts(self):
        # tools/hexa/build.py load: 같은 기록이 두 폴더에 있으면 한 번만 세고, 패치로 수치가 바뀐 스킬은 바뀐 뒤의 문구만 씁니다
        spec = importlib.util.spec_from_file_location("hexa_build", Path(__file__).resolve().parents[1] / "tools/hexa/build.py")
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)

        def record(replay_id, date, level, damage):
            skill = {"skill_name": "s VI", "skill_level": level, "skill_effect": f"{damage}%의 데미지로 1번 공격"}
            return {"info": {"basic_object": {"character_class": "시험"}, "skill_object": {"character_skill": [skill]},
                             "hexa_matrix_object": {"hexa_core_object": {"character_hexa_core_equipment": []}}},
                    "result": {"end_type": "1", "total_damage": 1}, "replay": {"replay_id": replay_id, "register_date": date, "period_no": 5}}
        with tempfile.TemporaryDirectory() as root:
            for folder, name, item in (("a", "1", record("r1", "2026-10-01", 30, 100)), ("b", "1", record("r1", "2026-10-01", 30, 100)),
                                       ("a", "2", record("r2", "2026-10-02", 29, 97)), ("a", "3", record("r3", "2026-11-05", 30, 200))):
                Path(root, folder).mkdir(exist_ok=True)
                Path(root, folder, f"{name}.json").write_text(json.dumps(item), encoding="utf-8")
            records, texts, _, _ = build.load([Path(root, "a"), Path(root, "b")], ["시험"])
        self.assertEqual((len(records["시험"]), dict(texts["시험"]["s VI"])), (3, {30: 200.0}))  # 10월의 29레벨 문구(패치 전)도 버립니다

        # effects_of: targets 가 표면 대상마다 그 숫자가 uptime 인 효과로 풀고, known 은 문구가 없는 레벨의 값입니다 (복사형 버프)
        config = {"core": "B", "text": "b 강화", "pattern": r"(\d+)%로 반영", "zero": 40, "known": {"1": 61}, "base": 100, "targets": {"x": 0.5, "y": 1.0}}
        cores = [{"name": "B", "skills": [{"name": "x"}, {"name": "y"}]}]
        with patch.dict(build.HEXA, {"effect": {"시험": [config]}}), contextlib.redirect_stdout(io.StringIO()):  # 빌드 로그는 버립니다
            effects = build.effects_of("시험", {"b 강화": {30: "90%로 반영"}}, cores, set())
        self.assertEqual([(effect["targets"], effect["uptime"], effect["values"][:2], effect["values"][30]) for effect in effects],
                         [(["x"], 0.5, [40.0, 61.0], 90.0), (["y"], 1.0, [40.0, 61.0], 90.0)])


if __name__ == "__main__":
    unittest.main()
