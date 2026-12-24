from __future__ import annotations

import hashlib


def pick_model(
    customer_id: str | None,
    canary_share: float,
) -> str:
    """Assign a customer to a stable model variant."""

    if customer_id is None or canary_share <= 0:
        return "champion"

    bucket = (
        int(
            hashlib.md5(
                customer_id.encode("utf-8"),
                usedforsecurity=False,
            ).hexdigest(),
            16,
        )
        % 10000
    )

    if bucket < canary_share * 10000:
        return "canary"

    return "champion"
