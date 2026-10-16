from __future__ import annotations

import math
from collections.abc import Sequence


def vector_literal(vec: Sequence[float]) -> str:
    """pgvector text form ('[0.1,0.2]') for a ``%s::vector`` parameter."""
    values = [float(x) for x in vec]
    if not values or not all(math.isfinite(x) for x in values):
        raise ValueError("embedding must be a non-empty vector of finite numbers")
    return "[" + ",".join(repr(x) for x in values) + "]"
