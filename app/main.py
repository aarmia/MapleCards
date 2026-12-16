import asyncio
import hashlib
import json
import logging
import mimetypes
import os
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager, suppress
from typing import Annotated

import httpx
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import ClientDisconnect

from app.analyzer import build_report, unsupported_registry
from app.errors import AppError
from app.hexa import HEXA_CLASSES
from app.logging_setup import configure_logging
from app.market_prices import current_json as pricing_json
from app.rate_limit import RateLimitedError, SlidingWindowRateLimiter, client_ip, hash_ip
from app.request_tracker import DiagnosticRequestTracker
from app.scoring_config import GRADES
from app.scraper import NexonAPIError, NexonAPIHandler
from app.settings import Settings

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

logger = logging.getLogger(__name__)

settings = Settings.from_env()

nexon_api = NexonAPIHandler(
    timeout=httpx.Timeout(
        connect=settings.nexon_connect_timeout,
        read=settings.nexon_read_timeout,
        write=settings.nexon_read_timeout,
        pool=5.0,
    )
)


async def unsupported_summary_loop(interval_seconds: float):
    """미지원 옵션 집계를 주기적으로 한 줄로 남깁니다. 처음 본 옵션은 analyzer 가 그 자리에서 WARNING 으로 알립니다."""
    while True:
        await asyncio.sleep(interval_seconds)
        summary = unsupported_registry.summary(top=20)
        if summary["total"]:
            logger.info("unsupported_options_summary", extra=summary)


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging(settings.log_format, settings.log_level)
    logger.info(
        "startup",
        extra={
            "concurrency": settings.diagnosis_concurrency,
            "queue_max_waiting": settings.queue_max_waiting,
            "queue_wait_timeout": settings.queue_wait_timeout,
        },
    )
    await nexon_api.start()
    summary_task = asyncio.create_task(unsupported_summary_loop(settings.unsupported_summary_interval))
    try:
        yield
    finally:
        summary_task.cancel()
        with suppress(asyncio.CancelledError):
            await summary_task
        await nexon_api.close()


app = FastAPI(lifespan=lifespan)

# 동시 진단 수 제한, 대기열 상한·타임아웃, 요청별 진행 상태 추적. 워커 프로세스 1개를 전제로 메모리에만 둡니다.
request_tracker = DiagnosticRequestTracker(
    concurrency=settings.diagnosis_concurrency,
    max_waiting=settings.queue_max_waiting,
    wait_timeout=settings.queue_wait_timeout,
)

# 분석(CPU 계산)을 스레드 하나로 제한합니다 (check_items 참고).
analysis_slot = asyncio.Semaphore(1)
# 분석 스레드가 도는 동안 이벤트 루프는 소켓 호출마다 GIL 을 돌려받으려고 교대 주기(기본 5ms)만큼 기다립니다.
# 주기를 0.5ms 로 줄여 그 대기를 없앱니다. 측정(Windows, 진단 8건 동시): 루프 지연 최대 약 600ms → 약 50ms, 처리 시간 +10%.
sys.setswitchinterval(0.0005)

# IP 당 진단 요청 제한. /check-items 에만 적용하고 진행 상태 폴링과 정적 파일은 세지 않습니다.
rate_limiter = SlidingWindowRateLimiter(
    [(settings.rate_limit_per_10min, 600.0), (settings.rate_limit_per_hour, 3600.0)],
)

# 경로 설정
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))
static_dir = os.path.join(BASE_DIR, "static")
favicon_path = os.path.join(static_dir, "images", "favicon.ico")

# robots.txt / sitemap.xml / 공유 미리보기(og:url·og:image)에 쓰는 공개 주소. 배포 환경에서는 SITE_URL 환경 변수로 덮어쓸 수 있습니다.
SITE_URL = os.getenv("SITE_URL", "https://meculator.onrender.com").rstrip("/")


def _static_asset_version(path: str) -> str:
    """정적 파일 내용이 바뀔 때만 URL 버전을 변경합니다."""
    try:
        with open(path, "rb") as asset:
            return hashlib.sha256(asset.read()).hexdigest()[:12]
    except OSError:
        return "missing"


APP_JS_VERSION = _static_asset_version(os.path.join(static_dir, "js", "app.js"))
# 등급·색 컷오프(app/data/grades.toml). 페이지에 심어 두어 진단 전에도 도움말이 같은 값을 보여줍니다.
GRADES_JSON = json.dumps(GRADES.raw, ensure_ascii=False)

# Python 3.12 는 .webp 와 .woff2 를 몰라 로고가 text/plain, 랭크 글꼴이 application/octet-stream 으로 나갑니다 (.webp 는 3.13 부터 기본 포함).
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("font/woff2", ".woff2")


class CachedStaticFiles(StaticFiles):
    """정적 파일에 캐시 기간을 붙입니다. 내용이 바뀌면 주소도 바뀌는 파일(vendor 는 이름에 버전, app.js 는 ?v=)은 1년,
    나머지(이미지)는 하루. 기간이 없으면 방문할 때마다 파일마다 서버에 다시 묻습니다."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            versioned = "/vendor/" in scope["path"] or b"v=" in scope.get("query_string", b"")
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if versioned else "public, max-age=86400"
        return response


if os.path.exists(static_dir):
    app.mount("/static", CachedStaticFiles(directory=static_dir), name="static")
else:
    print(f"⚠️ Warning: Static directory not found at {static_dir}")


@app.exception_handler(AppError)
async def app_error_handler(_: Request, exc: AppError):
    # Nexon 오류, 대기열 초과 등 사용자에게 보여줄 오류는 모두 같은 모양으로 내려갑니다.
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload(), headers=headers)


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    if os.path.exists(favicon_path):
        return FileResponse(favicon_path, media_type="image/x-icon")
    return Response(status_code=204)


async def _page(request: Request, name: str, **extra):
    return templates.TemplateResponse(
        request=request,
        name=name,
        # 시세: 스타포스·시드링·소울 비용은 화면이 계산합니다. 원격 prices.json 이 있으면 배포 없이 바뀝니다.
        context={"app_js_version": APP_JS_VERSION, "grades_json": GRADES_JSON, "pricing_json": await pricing_json(settings.prices_url),
                 "site_url": SITE_URL, **extra},
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    return await _page(request, "index.html")


# 헥사 강화 순서 시험 화면. 검색에 걸리지 않게 noindex 를 달고 sitemap 에도 넣지 않습니다.
@app.get("/beta", response_class=HTMLResponse)
async def beta_page(request: Request):
    return await _page(request, "beta.html", hexa_classes=" · ".join(HEXA_CLASSES["classes"]))


# 같은 강화 순서를 목록 대신 '가진 조각으로 어디까지'로 보는 시험 화면
@app.get("/beta/budget", response_class=HTMLResponse)
async def beta_budget_page(request: Request):
    return await _page(request, "beta_budget.html", hexa_classes=" · ".join(HEXA_CLASSES["classes"]))


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots_txt():
    return f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml"


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml():
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{SITE_URL}/</loc></url>\n"
        "</urlset>\n"
    )
    return Response(content=body, media_type="application/xml")


@app.get("/request-status/{request_id}")
async def request_status(request_id: str):
    return await request_tracker.status(request_id)


async def client_disconnected(request: Request) -> bool:
    """슬롯을 받은 시점에 브라우저가 이미 떠났는지 확인합니다.

    Starlette 는 연결이 끊겨도 핸들러를 취소하지 않으므로, 대기 중 탭을 닫은 요청이
    Nexon API 호출 9건을 그대로 쓰는 것을 여기서 막습니다.
    """
    try:
        # GET 의 빈 본문 메시지를 먼저 소비해야 그 뒤의 disconnect 메시지를 읽을 수 있습니다.
        await request.body()
    except ClientDisconnect:
        return True
    return await request.is_disconnected()


def _elapsed_ms(since: float) -> int:
    return round((time.perf_counter() - since) * 1000)


# 사용자 과실이 아니라 서버 혼잡을 뜻하는 코드. 운영 로그에서 바로 보이도록 WARNING 으로 남깁니다.
_CONGESTION_CODES = {"QUEUE_FULL", "QUEUE_TIMEOUT", "RATE_LIMITED"}
# 메이플스토리 닉네임은 한글 6자 · 영문/숫자 12자까지입니다.
MAX_NICKNAME_LENGTH = 12


@app.get("/check-items/{character_name}")
async def check_items(
    request: Request,
    character_name: str,
    request_id: Annotated[str | None, Query()] = None,
):
    started = time.perf_counter()
    ip, ip_source = client_ip(request.headers, request.client.host if request.client else None, settings.client_ip_xff_position)
    # 진단 1건당 'diagnosis' 이벤트 한 줄. 캐릭터 이름과 원본 IP 는 남기지 않습니다.
    event: dict = {
        "request_id": request_id,
        "outcome": "crash",
        "http_status": 500,
        "code": "INTERNAL_ERROR",
        "client_ip_hash": hash_ip(ip),
        "ip_source": ip_source,
    }
    try:
        # 닉네임이 될 수 없는 입력은 Nexon API 를 부르지 않고 돌려보냅니다 (호출 한도 보호).
        character_name = character_name.strip()
        if not character_name or len(character_name) > MAX_NICKNAME_LENGTH or any(ch.isspace() for ch in character_name):
            raise AppError("닉네임을 다시 확인해주세요. 공백 없이 12자 이내입니다.", status_code=400, code="INVALID_NICKNAME")
        retry_after = rate_limiter.check(ip)
        if retry_after is not None:
            raise RateLimitedError(retry_after)

        async with request_tracker.track(request_id) as tracked_request_id:
            event["queue_wait_ms"] = _elapsed_ms(started)
            if await client_disconnected(request):
                # 떠난 클라이언트에게 보낼 응답은 없습니다. 499 는 로그 구분용 상태입니다.
                event.update(outcome="client_disconnected", http_status=499, code=None)
                return Response(status_code=499)

            nexon_started = time.perf_counter()
            ocid = await nexon_api.get_ocid(character_name)
            await request_tracker.set_stage(tracked_request_id, "equipment")

            basic_info, item_data, stat_data, (extras, extras_failed) = await asyncio.gather(
                nexon_api.get_character_basic(ocid),
                nexon_api.get_character_item(ocid),
                nexon_api.get_character_stat(ocid),
                nexon_api.get_stat_extras(ocid),
            )
            event["nexon_ms"] = _elapsed_ms(nexon_started)
            if extras_failed:
                # 심볼·하이퍼스탯 등 추가 조회 실패. 진단은 계속되고 잠재 환산은 추정값을 씁니다.
                event["extras_failed"] = extras_failed

            if not basic_info or not item_data:
                raise NexonAPIError("캐릭터 장비 데이터가 비어 있습니다.", status_code=502, code="NEXON_EMPTY_DATA")

            await request_tracker.set_stage(tracked_request_id, "analysis")
            analysis_started = time.perf_counter()
            unsupported: Counter = Counter()
            # 분석은 CPU 계산(약 0.5초)이라 스레드로 넘깁니다. 이벤트 루프에서 돌리면 그동안 페이지·진행 상태 조회·
            # 다른 진단의 Nexon 응답 처리가 모두 멈춥니다. 한 번에 하나만 돌립니다: 스레드가 여럿이면 GIL 을 두고
            # 이벤트 루프와 경쟁해 응답이 다시 초 단위로 밀리고, 처리량은 어차피 늘지 않습니다.
            async with analysis_slot:
                report = await asyncio.to_thread(
                    build_report, character_name, basic_info, item_data, stat_data, unsupported=unsupported, extras=extras)
            report["grades"] = GRADES.raw
            # dict 를 그대로 돌려주면 FastAPI 가 jsonable_encoder 로 한 번 더 훑습니다(1건당 약 3ms). 직접 직렬화합니다.
            # FastAPI JSONResponse 와 같은 옵션(공백 없는 구분자, NaN 금지)으로 바이트 단위까지 동일하게 유지합니다.
            body = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            event.update(
                outcome="ok",
                http_status=200,
                code=None,
                analysis_ms=_elapsed_ms(analysis_started),
                character_class=report["class"],
                character_level=report["level"],
                item_count=len(report["results"]),
                response_bytes=len(body),
                unsupported_count=sum(unsupported.values()),
                unsupported_top=[
                    {"type": potential_type, "option": option, "count": count}
                    for (potential_type, option), count in unsupported.most_common(5)
                ],
            )
            return Response(content=body, media_type="application/json")
    except AppError as exc:
        event.update(outcome="error", http_status=exc.status_code, code=exc.code)
        raise
    finally:
        event["total_ms"] = _elapsed_ms(started)
        event.update(request_tracker.snapshot())
        congested = event["code"] in _CONGESTION_CODES
        level = logging.WARNING if congested or event["http_status"] >= 500 else logging.INFO
        logger.log(level, "diagnosis", extra=event)
