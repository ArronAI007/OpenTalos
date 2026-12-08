"""Shift UTC rollup buckets into a user timezone (015 US5)."""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterable
from zoneinfo import ZoneInfo

GRANULARITY = {
    "hourly": "%Y-%m-%dT%H",
    "hourly_series": "%Y-%m-%dT%H",
    "daily": "%Y-%m-%d",
    "daily_series": "%Y-%m-%d",
    "heatmap": "%Y-%m-%d",
}
_NUMERIC = {
    "requests", "total_tokens", "input_tokens", "output_tokens", "cached_tokens",
    "cache_write_tokens", "reasoning_tokens", "cost_usd", "duration_ms",
    "gateway_output_tokens", "gateway_duration_ms", "timed_output_tokens",
    "session_requests", "gateway_requests", "unpriced_requests",
}


def validate_timezone(value: str) -> str:
    if not value:
        return ""
    ZoneInfo(value)  # raises for unknown names
    return value


def _shift(bucket: str, tz: str) -> str:
    if not bucket:
        return bucket
    if len(bucket) == 13:
        moment = datetime.datetime.strptime(bucket, "%Y-%m-%dT%H").replace(tzinfo=datetime.UTC)
        return moment.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%dT%H")
    moment = datetime.datetime.strptime(bucket[:10], "%Y-%m-%d").replace(tzinfo=datetime.UTC)
    return moment.astimezone(ZoneInfo(tz)).strftime("%Y-%m-%d")


def _aggregate(rows: Iterable[dict], tz: str, group_keys: tuple[str, ...]) -> list[dict]:
    merged: dict[tuple, dict] = {}
    for row in rows:
        shifted = {**row, "bucket": _shift(str(row["bucket"]), tz)}
        key = (shifted["bucket"], *(shifted.get(name) for name in group_keys))
        current = merged.get(key)
        if current is None:
            merged[key] = shifted
            continue
        for field, value in shifted.items():
            if field in _NUMERIC and isinstance(value, (int, float)):
                current[field] = current.get(field, 0) + value
    return sorted(merged.values(), key=lambda item: str(item["bucket"]))


def shift_report(report: dict, timezone: str) -> dict:
    if not timezone:
        return report
    if "hourly" in report:
        report["hourly"] = _aggregate(report["hourly"], timezone, ())
    if "daily" in report:
        report["daily"] = _aggregate(report["daily"], timezone, ())
    if "heatmap" in report:
        report["heatmap"] = _aggregate(report["heatmap"], timezone, ())
    if "hourly_series" in report:
        report["hourly_series"] = _aggregate(
            report["hourly_series"], timezone, ("model_resolved", "provider", "client_name")
        )
    if "daily_series" in report:
        report["daily_series"] = _aggregate(
            report["daily_series"], timezone, ("model_resolved", "provider", "client_name")
        )
    return report
