"""시장 시세(노작·연마석·소울 에테르): 번들 TOML 위에 원격 prices.json 을 덮어써 배포 없이 시세를 바꿉니다.

PRICES_URL(https) 이 비어 있으면 번들값만 씁니다. 12시간마다 다시 받고, 실패하거나 형식이 틀리면
마지막 정상값을 유지한 채 10분 뒤 다시 시도합니다. 워커마다 따로 받습니다(워커 사이 최대 12시간 차이).

prices.json 형식 (prices 브랜치):
  {"as_of": "2026-12-08",
   "items": [{"name": "근원의 속삭임", "price": 504.4}, {"name": "에테르넬", "parts": ["장갑", "신발", "망토"], "price": 14.5}],
   "materials": {"생명의 연마석": 5.89}}
items 는 이름과 parts 가 같은 번들 항목의 시세를 바꾸고, 없는 항목은 앞에 더합니다(더 넓은 이름보다 먼저 맞도록).
"""

import asyncio
import copy
import json
import logging
import time

import httpx

from app.spec_up import pricing_config

logger = logging.getLogger(__name__)

TTL_SECONDS = 12 * 3600
RETRY_SECONDS = 600
MAX_BYTES = 200_000
MAX_PRICE = 100_000  # 억


def to_json(pricing: dict) -> str:
    # <script> 안에 심으므로 '<' 를 이스케이프해 원격 문자열이 태그를 닫지 못하게 합니다.
    return json.dumps(pricing, ensure_ascii=False).replace("<", "\\u003c")


def merge(base: dict, remote) -> dict:
    """원격 시세를 검사해 번들 설정 위에 덮어쓴 새 설정. 하나라도 틀리면 ValueError (일부만 적용하지 않음)."""
    if not isinstance(remote, dict):
        raise ValueError("prices.json 은 객체여야 합니다")

    def price(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_PRICE:
            raise ValueError(f"시세는 0~{MAX_PRICE} 숫자여야 합니다: {value!r}")
        return value

    out = copy.deepcopy(base)
    table, added = out["base_price"]["item"], []
    items = remote.get("items", [])
    if not isinstance(items, list):
        raise ValueError("items 는 목록이어야 합니다")
    for row in items:
        name, parts = (row.get("name"), row.get("parts")) if isinstance(row, dict) else (None, None)
        if not isinstance(name, str) or not 0 < len(name) <= 50 \
                or (parts is not None and not (isinstance(parts, list) and all(isinstance(p, str) for p in parts))):
            raise ValueError(f"items 항목에는 name(문자열)과 선택 parts(문자열 목록)가 필요합니다: {row!r}")
        hit = next((entry for entry in table if entry["name"] == name and entry.get("parts") == parts), None)
        if hit:
            hit["price"] = price(row.get("price"))
        else:
            added.append({"name": name, **({"parts": parts} if parts else {}), "price": price(row.get("price"))})
    out["base_price"]["item"] = added + table
    materials = remote.get("materials", {})
    if not isinstance(materials, dict):
        raise ValueError("materials 는 {이름: 시세} 여야 합니다")
    for name, value in materials.items():
        out["materials"][name] = price(value)
    if "as_of" in remote:
        if not isinstance(remote["as_of"], str) or len(remote["as_of"]) > 20:
            raise ValueError("as_of 는 20자 이하 문자열이어야 합니다")
        out["as_of"] = remote["as_of"]
    return out


_lock = asyncio.Lock()
_state = {"json": to_json(pricing_config()), "next": 0.0}


async def current_json(url: str) -> str:
    """페이지에 심을 시세 JSON. url(PRICES_URL)이 있고 받을 때가 됐으면 원격을 받아 갱신합니다 (실패하면 지금 값 그대로)."""
    if not url or time.monotonic() < _state["next"]:
        return _state["json"]
    if _lock.locked():  # 다른 요청이 받는 중이면 기다리지 않고 지금 값 (원격이 느려도 첫 화면이 멈추지 않게)
        return _state["json"]
    async with _lock:
        if time.monotonic() >= _state["next"]:
            try:
                async with httpx.AsyncClient(timeout=2.0) as client:
                    response = await client.get(url)
                response.raise_for_status()
                if len(response.content) > MAX_BYTES:
                    raise ValueError(f"prices.json 이 {MAX_BYTES} 바이트를 넘습니다")
                _state["json"] = to_json(merge(pricing_config(), response.json()))
                _state["next"] = time.monotonic() + TTL_SECONDS
                logger.info("market prices refreshed")
            except (httpx.HTTPError, ValueError) as error:
                _state["next"] = time.monotonic() + RETRY_SECONDS
                logger.warning("market prices refresh failed, keeping current: %s", error)
    return _state["json"]
