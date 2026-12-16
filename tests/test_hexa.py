import unittest
from unittest.mock import patch

from app import hexa

# 마스터리 코어 M(딜 비중 50%, 문구 수치 1레벨 100 → 30레벨 390)과 강화 코어 E(비중 20%). 나머지 30%는 헥사와 무관한 딜.
CLASSES = {"built": "2026-12-15", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
    {"name": "M", "type": "마스터리 코어", "skills": [{"name": "m VI", "share": 0.5, "p1": 100, "p30": 390}]},
    {"name": "E", "type": "강화 코어", "skills": [{"name": "e 강화", "share": 0.2}]},
]}}}
LEVELS = {"character_hexa_core_equipment": [{"hexa_core_name": "M", "hexa_core_level": 10}, {"hexa_core_name": "E", "hexa_core_level": 9}]}


class HexaPlanTests(unittest.TestCase):
    def test_cores_are_ranked_by_gain_per_fragment(self):
        with patch.object(hexa, "HEXA_CLASSES", CLASSES):
            result = hexa.plan("시험", LEVELS, {"character_skill": []})
        # 현재 딜 = 0.3 + 0.5 × 190/390 + 0.2 × 119/160
        self.assertEqual(result["multiplier"], 0.6923)
        first, second = result["cores"]
        # M 10→11: 0.5 × 10/390 ÷ 0.6923 = 1.852%, 조각 40개. 10→20(조각 715개)보다 조각당 효율이 높습니다.
        self.assertEqual((first["core"], first["to"], first["fragments"], first["erda"], first["gain"]), ("M", 11, 40, 2, 1.852))
        # E 9→10: 최종 데미지 19% → 25%
        self.assertEqual((second["core"], second["to"], second["fragments"], second["erda"], second["gain"]), ("E", 10, 150, 8, 1.083))
        # 시험 화면의 코어별 표: 딜 비중 50%, 30레벨 대비 190/390
        self.assertEqual(result["table"][0], {"core": "M", "type": "마스터리 코어", "level": 10, "share": 50.0, "now": 48.7})

    def test_own_skill_text_replaces_the_estimate(self):
        skill = {"skill_name": "m VI", "skill_level": 10, "skill_effect": "200%의 데미지로 1번 공격", "skill_effect_next": "215%의 데미지로 1번 공격"}
        with patch.object(hexa, "HEXA_CLASSES", CLASSES):
            result = hexa.plan("시험", LEVELS, {"character_skill": [skill]})
            self.assertEqual(hexa.plan("없는 직업", LEVELS, {}), {"supported": False})
            self.assertIsNone(hexa.plan("시험", None, None))
            self.assertIsNone(hexa.plan("시험", {"character_hexa_core_equipment": []}, {}))  # 6차 전직 전
        # 0.5 × (215 − 200)/390 ÷ (0.3 + 0.5 × 200/390 + 0.2 × 119/160) = 2.727%
        self.assertEqual(result["cores"][0]["gain"], 2.727)

    def test_skill_unlocked_at_30_counts_only_there(self):
        classes = {"built": "2026-12-16", "classes": {"시험": {"records": 12, "periods": [6], "third": None, "cores": [
            {"name": "솔 헤카테", "type": "공용 코어", "skills": [{"name": "b", "share": 0.08, "p1": 100, "p30": 390}, {"name": "솔 헤카테 : 플레게톤", "share": 0.02}]},
        ]}}}
        levels = {"character_hexa_core_equipment": [{"hexa_core_name": "솔 헤카테", "hexa_core_level": 29}]}
        with patch.object(hexa, "HEXA_CLASSES", classes):
            result = hexa.plan("시험", levels, {"character_skill": []})
        # 29레벨 딜 = 0.9 + 0.08 × 380/390 (플레게톤 0.02 는 아직 없음) = 0.97795, 30레벨이 되면 1
        self.assertEqual((result["multiplier"], result["cores"][0]["to"], result["cores"][0]["gain"]), (0.9779, 30, 2.255))


if __name__ == "__main__":
    unittest.main()
