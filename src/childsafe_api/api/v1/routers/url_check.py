"""Layer-2 URL hostname reputation check endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from childsafe_api.api.v1.deps import (
    UrlCheckerDep,
    rate_limit_dependency,
    verify_demo_access,
)
from childsafe_api.schemas.url_check import URLCheckRequest, URLCheckResponse

router = APIRouter(prefix="/api/v1", tags=["security"])


@router.post(
    "/url/check",
    response_model=URLCheckResponse,
    dependencies=[
        Depends(verify_demo_access),
        Depends(rate_limit_dependency("url_check")),
    ],
)
async def check_url(
    req: URLCheckRequest,
    url_checker: UrlCheckerDep,
) -> URLCheckResponse:
    """Check an RFC-1035 hostname against blocklist and optional GSB v4 proxy."""
    result = await url_checker.check(req.hostname)
    return URLCheckResponse(
        hostname=result.hostname,
        blocked=result.blocked,
        category=result.category,
        cache_hit=result.cache_hit,
    )
