from __future__ import annotations

from morph_collector.sources.base import NoticeSiteAdapter
from morph_collector.sources.gh_apply import GhPurchaseRentAdapter, GhRentHouseAdapter
from morph_collector.sources.seoul_campustown import SeoulCampustownAdapter
from morph_collector.sources.seoul_youth import SeoulYouthAdapter

DEFAULT_SOURCE = "seoul_youth"

ADAPTERS: dict[str, NoticeSiteAdapter] = {
    "seoul_youth": SeoulYouthAdapter(),
    "seoul_campustown": SeoulCampustownAdapter(),
    "gh_purchase_rent": GhPurchaseRentAdapter(),
    "gh_rent_house": GhRentHouseAdapter(),
}


def list_sources() -> list[str]:
    return sorted(ADAPTERS.keys())


def get_adapter(source_key: str) -> NoticeSiteAdapter:
    if source_key not in ADAPTERS:
        available = ", ".join(list_sources())
        raise KeyError(f"Unknown source '{source_key}'. Available sources: {available}")
    return ADAPTERS[source_key]
