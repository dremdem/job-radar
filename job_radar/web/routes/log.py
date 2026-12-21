"""Route of the Log page: your recent actions, newest first, each linking to its vacancy.

``GET /log`` shows ``review_log.recent``; ``?kind=`` (a key of ``review_log.GROUPS``)
narrows it to decisions, applications, notes and events, or chat. U or Z on any page
undoes the last decision after a confirmation (#56, #92). See docs/queue.md#log.

Usage:
    import job_radar.web.routes.log as routes_log
"""

import fastapi
import fastapi.responses as fastapi_responses

import job_radar.review.log as review_log
import job_radar.web.deps as web_deps
import job_radar.web.templating as web_templating

router = fastapi.APIRouter()


@router.get("/log", response_class=fastapi_responses.HTMLResponse)
def log_page(
    request: fastapi.Request, session: web_deps.SessionDep, kind: str = ""
) -> fastapi_responses.HTMLResponse:
    kind = kind if kind in review_log.GROUPS else ""
    context = {
        "entries": review_log.recent(session, kind),
        "kind": kind,
        "groups": review_log.GROUPS,
        "limit": review_log.DEFAULT_LIMIT,
    }
    return web_templating.templates.TemplateResponse(request, "log.html", context)
