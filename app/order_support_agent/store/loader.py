import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any


def _data_dir() -> Path:
    if override := os.getenv("MOCK_DATA_DIR"):
        return Path(override)

    bundled = Path(__file__).resolve().parent.parent / "mock_data"
    if bundled.is_dir():
        return bundled

    return Path(__file__).resolve().parents[3] / "mock" / "data"


@lru_cache(maxsize=1)
def _load_json(filename: str) -> dict[str, Any]:
    path = _data_dir() / filename
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def get_customers() -> dict[str, Any]:
    return _load_json("customers.json")


def get_orders() -> dict[str, Any]:
    return _load_json("orders.json")


def get_shipments() -> dict[str, Any]:
    return _load_json("shipments.json")
