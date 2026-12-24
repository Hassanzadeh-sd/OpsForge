"""Feature router registration utility.

reuse production-proven handlers during the migration and only  URL ownership into separate files.
when moving the implementation later, replace only  runtime handler of the same name, without changing the frontend contract.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from fastapi import APIRouter


RouteSpec = tuple[str, str, str]


def build_feature_router(
    runtime: Mapping[str, Any],
    routes: Sequence[RouteSpec],
    *,
    tag: str,
) -> APIRouter:
    """Register routes from the feature manifest and verify the handlers exist at startup."""
    router = APIRouter(tags=[tag])
    for method, path, handler_name in routes:
        handler: Callable[..., Any] | None = runtime.get(handler_name)
        if handler is None:
            raise RuntimeError(f"Feature routers {tag} Missing handler: {handler_name}")
        router.add_api_route(path, handler, methods=[method])
    return router

