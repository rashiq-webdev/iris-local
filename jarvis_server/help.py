"""The Help Center API: /api/v1/help/*.

Reads are for anyone signed in (Jarvis Desktop, a paired phone, the HUD): the knowledge base is public product text.
Writes are only the local feedback file (permission action help.feedback). The read-only diagnostic preview needs a
confirmed request from this PC. The Help AI rewrite is opt-in per request and never changes sources or actions
(jarvis_core/help_service.py, help_ai.py).
"""
import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import help_service

from . import web

ASK_BODY = 8192
SMALL = 16384


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def _reads(handler):
    """Signed in, then the handler. Help never needs a device grant."""

    async def guarded(request):
        if not web.authorized(request):
            return web.denied()
        try:
            return await handler(request)
        except help_service.HelpUnavailable as error:
            return _error(str(error), 503)

    guarded.__name__, guarded.__doc__ = handler.__name__, handler.__doc__
    return guarded


def _param(request, name, limit=300):
    return str(request.query_params.get(name, ""))[:limit]


async def categories(request):
    return JSONResponse(await anyio.to_thread.run_sync(help_service.categories, _param(request, "lang", 5)))


async def search(request):
    query, lang, screen = _param(request, "q"), _param(request, "lang", 5), _param(request, "screen", 40)
    category = _param(request, "category", 40) or None
    if not query.strip():
        data = await anyio.to_thread.run_sync(lambda: help_service.list_articles(category, lang))
        return JSONResponse({"query": "", "results": data})
    data = await anyio.to_thread.run_sync(lambda: help_service.search(query, lang, {"screen": screen}, category))
    return JSONResponse({"query": query[:300], "results": data})


async def context(request):
    data = await anyio.to_thread.run_sync(lambda: help_service.for_context({"screen": _param(request, "screen", 40)}, _param(request, "lang", 5)))
    return JSONResponse({"results": data})


async def article(request):
    found = await anyio.to_thread.run_sync(help_service.article, request.path_params["article_id"][:80], _param(request, "lang", 5))
    if found is None:
        return _error("No such help article.", 404)
    return JSONResponse(found)


async def faq(request):
    data = await anyio.to_thread.run_sync(lambda: help_service.faq(_param(request, "lang", 5), _param(request, "category", 40) or None))
    return JSONResponse({"faq": data})


async def flows(request):
    return JSONResponse({"flows": help_service.flows(), "brand": help_service.brand()})


async def run_flow(request):
    body = await web.json_body(request, SMALL)
    try:
        result = await anyio.to_thread.run_sync(help_service.run_flow, body.get("flow_id"), body.get("snapshot"))
    except ValueError as error:
        return _error(str(error), 400)
    return JSONResponse(result)


async def diagnostics_preview(request):
    # confirmed:true from this PC (permission action help.diagnostics): the user clicked "Check", this only READS
    refused = await web.check(request, "help.diagnostics")
    if refused is not None:
        return refused
    return JSONResponse(await anyio.to_thread.run_sync(help_service.diagnostics_preview))


async def tours(request):
    return JSONResponse({"tours": await anyio.to_thread.run_sync(help_service.tours, _param(request, "lang", 5))})


async def tour(request):
    found = await anyio.to_thread.run_sync(help_service.tour, request.path_params["tour_id"][:40], _param(request, "lang", 5))
    if found is None:
        return _error("No such tour.", 404)
    return JSONResponse(found)


async def quick_check(request):
    # Pure computation on the snapshot the user previewed (re-normalised); reads nothing new.
    body = await web.json_body(request, SMALL)
    return JSONResponse(await anyio.to_thread.run_sync(help_service.quick_check, body.get("snapshot")))


async def support_report(request):
    # Confirmed, from this PC (permission action help.support_report). "preview" builds the text for the user to read;
    # "save" writes the previewed report to a local file. Nothing is ever sent anywhere.
    refused = await web.check(request, "help.support_report")
    if refused is not None:
        return refused
    body = await web.json_body(request, SMALL)
    if body.get("action") == "save":
        try:
            return JSONResponse(await anyio.to_thread.run_sync(help_service.save_support_report, body.get("digest")))
        except help_service.ReportChanged as error:
            return _error(str(error), 409)
        except OSError:
            return _error("The report could not be saved on this PC.", 500)
    if body.get("action") != "preview":
        return _error("Choose preview or save.", 400)
    return JSONResponse(await anyio.to_thread.run_sync(help_service.support_report))


async def feedback(request):
    refused = await web.check(request, "help.feedback")
    if refused is not None:
        return refused
    body = await web.json_body(request, SMALL)
    try:
        entry = await anyio.to_thread.run_sync(lambda: help_service.save_feedback(
            body.get("kind"), body.get("article_id"), body.get("note", ""), body.get("lang", "en")))
    except ValueError as error:
        return _error(str(error), 400)
    return JSONResponse({"ok": True, "saved": {"kind": entry["kind"], "article_id": entry["article_id"]}})


async def ask(request):
    # Only the question, language, screen and the rewrite choice are read from the body; nothing else can reach the model.
    body = await web.json_body(request, ASK_BODY)
    context_in = body.get("context") if isinstance(body.get("context"), dict) else {}
    result = await anyio.to_thread.run_sync(lambda: help_service.ask(
        body.get("question") if isinstance(body.get("question"), str) else "", body.get("lang", "en"),
        {"screen": context_in.get("screen")}, body.get("rewrite") is True))
    return JSONResponse(result)


ROUTES = [
    Route("/api/v1/help/categories", _reads(categories), methods=["GET"]),
    Route("/api/v1/help/search", _reads(search), methods=["GET"]),
    Route("/api/v1/help/context", _reads(context), methods=["GET"]),
    Route("/api/v1/help/article/{article_id}", _reads(article), methods=["GET"]),
    Route("/api/v1/help/faq", _reads(faq), methods=["GET"]),
    Route("/api/v1/help/flows", _reads(flows), methods=["GET"]),
    Route("/api/v1/help/troubleshoot/run", _reads(run_flow), methods=["POST"]),
    Route("/api/v1/help/diagnostics/preview", _reads(diagnostics_preview), methods=["POST"]),
    Route("/api/v1/help/tours", _reads(tours), methods=["GET"]),
    Route("/api/v1/help/tour/{tour_id}", _reads(tour), methods=["GET"]),
    Route("/api/v1/help/troubleshoot/quick", _reads(quick_check), methods=["POST"]),
    Route("/api/v1/help/support-report", _reads(support_report), methods=["POST"]),
    Route("/api/v1/help/feedback", _reads(feedback), methods=["POST"]),
    Route("/api/v1/help/ask", _reads(ask), methods=["POST"]),
]
