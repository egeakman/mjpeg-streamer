"""The removal date of deprecated names, and the warning for deprecated Stream methods."""

from __future__ import annotations

import warnings

REMOVAL_DATE = "2028-01-01"


def deprecated(old: str, new: str) -> None:
    warnings.warn(
        f"Stream.{old}() is deprecated and will be removed in the first release on or after {REMOVAL_DATE}; "
        f"use Stream.{new}() instead.",
        DeprecationWarning,
        stacklevel=3,
    )
