from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any


class TradebotJSONEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, Enum):
            return obj.value
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, Path):
            return str(obj)
        if is_dataclass(obj):
            return asdict(obj)
        return super().default(obj)


def dumps(data: Any, *, pretty: bool = False) -> str:
    return json.dumps(
        data,
        cls=TradebotJSONEncoder,
        indent=2 if pretty else None,
        sort_keys=True,
    )


def print_json(data: Any, *, flush: bool = False) -> None:
    print(dumps(data), flush=flush)

