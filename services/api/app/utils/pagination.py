"""Shared server-side pagination for list endpoints.

A list endpoint opts in with `p: PageParams | None = Depends(page_params)`:
  * no `page` in the query  -> p is None and the endpoint returns its usual plain list (used by pickers,
    the dashboard counters and anything else that needs the whole, already-bounded list);
  * `?page=N&page_size=S`   -> it returns one page in the standard envelope:
        {"items": [...], "total": 125, "page": 1, "page_size": 10, "pages": 13}

Page sizes are limited to the ones the UI offers. A page past the end is clamped to the last page, so deleting
the last row on the last page still shows records instead of an empty table; the envelope reports the page served.
"""

import math
from dataclasses import dataclass

from fastapi import HTTPException, Query

PAGE_SIZES = (10, 20, 50, 100)


DEFAULT_PAGE_SIZE = 10


@dataclass(frozen=True)
class PageParams:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    page: int | None = Query(default=None, ge=1, le=1_000_000, description="1-based page number; omit for the full list"),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE, description="Records per page: 10, 20, 50 or 100"),
) -> PageParams | None:
    if page_size not in PAGE_SIZES:
        raise HTTPException(status_code=422, detail="page_size must be one of 10, 20, 50 or 100")
    return PageParams(page, page_size) if page is not None else None


def page_count(total: int, page_size: int) -> int:
    return max(1, math.ceil(total / page_size))


def clamp(p: PageParams, total: int) -> PageParams:
    """The requested page, or the last page if the request is past the end."""
    return PageParams(min(p.page, page_count(total, p.page_size)), p.page_size)


def envelope(items: list, total: int, p: PageParams, **extra) -> dict:
    return {"items": items, "total": total, "page": p.page, "page_size": p.page_size,
            "pages": page_count(total, p.page_size), **extra}


def paginate(query, p: PageParams):
    """Count the filtered query, then fetch one page of it (the query must already be ordered).

    Returns (rows, total, effective PageParams)."""
    total = query.order_by(None).count()
    p = clamp(p, total)
    return query.offset(p.offset).limit(p.page_size).all(), total, p
