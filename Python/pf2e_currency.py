# SPDX-License-Identifier: AGPL-3.0-only
"""Player-facing PF2e prices derived from exact copper totals."""


def format_currency(copper):
    parts = []
    for label, value in (("pp", 1000), ("gp", 100), ("sp", 10), ("cp", 1)):
        quantity, copper = divmod(copper, value)
        if quantity:
            parts.append(f"{quantity} {label}")
    return " ".join(parts) or "0 cp"
