import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app import market_prices
from app.spec_up import pricing_config

URL = "https://example.test/prices.json"


class MarketPricesTests(unittest.IsolatedAsyncioTestCase):
    def test_merge_updates_known_items_prepends_new_and_rejects_bad_values(self):
        remote = {"as_of": "2026-12-09", "materials": {"생명의 연마석": 6},
                  "items": [{"name": "근원의 속삭임", "price": 500},
                            {"name": "에테르넬", "parts": ["장갑", "신발", "망토"], "price": 15},
                            {"name": "새 아이템", "price": 1}]}
        merged = market_prices.merge(pricing_config(), remote)
        table = merged["base_price"]["item"]
        self.assertEqual(table[0], {"name": "새 아이템", "price": 1})  # 없는 항목은 앞에
        self.assertEqual(next(e["price"] for e in table if e["name"] == "근원의 속삭임"), 500)
        self.assertEqual(next(e["price"] for e in table if e.get("parts") == ["장갑", "신발", "망토"]), 15)
        self.assertEqual((merged["materials"]["생명의 연마석"], merged["as_of"]), (6, "2026-12-09"))
        self.assertNotEqual(next(e["price"] for e in pricing_config()["base_price"]["item"] if e["name"] == "근원의 속삭임"), 500)
        for bad in ({"items": [{"name": "근원의 속삭임", "price": -1}]}, {"items": [{"price": 1}]},
                    {"materials": {"생명의 연마석": "5"}}, [], {"as_of": 20261209}):
            with self.assertRaises(ValueError):
                market_prices.merge(pricing_config(), bad)
        self.assertIn("\\u003c/script>", market_prices.to_json({"as_of": "</script>"}))  # 페이지 스크립트를 닫지 못함

    async def test_refresh_applies_remote_and_keeps_it_when_the_next_fetch_fails(self):
        request = httpx.Request("GET", URL)
        ok = httpx.Response(200, json={"items": [{"name": "근원의 속삭임", "price": 123}]}, request=request)
        bundled = market_prices.to_json(pricing_config())
        with patch.dict(market_prices._state, {"json": bundled, "next": 0.0}), \
                patch("httpx.AsyncClient.get", AsyncMock(return_value=ok)):
            fresh = json.loads(await market_prices.current_json(URL))
            self.assertEqual(next(e["price"] for e in fresh["base_price"]["item"] if e["name"] == "근원의 속삭임"), 123)
            market_prices._state["next"] = 0.0
            with patch("httpx.AsyncClient.get", AsyncMock(side_effect=httpx.ConnectError("down"))):
                self.assertEqual(json.loads(await market_prices.current_json(URL)), fresh)  # 실패하면 마지막 정상값
            self.assertGreater(market_prices._state["next"], 0.0)  # 10분 뒤 다시 시도


if __name__ == "__main__":
    unittest.main()
