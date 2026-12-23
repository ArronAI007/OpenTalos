"""Explainable model routing groups, quota filtering, and session stickiness."""

from __future__ import annotations

import datetime
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from model_platform.control_plane import ControlPlaneStore

from gateway.request_log import GatewayRequestLog
from gateway.resolver import ModelResolutionError, ModelResolver, ResolvedModel


class RoutingError(ValueError):
    """Raised when routing configuration or eligible candidates are invalid."""

    def __init__(
        self,
        message: str,
        *,
        excluded: list[dict[str, Any]] | None = None,
        failure_class: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.excluded = excluded or []
        self.failure_class = failure_class
        self.status_code = status_code


@dataclass(frozen=True)
class WeightedCandidate:
    model: ResolvedModel
    target: str
    weight: float = 1.0


@dataclass(frozen=True)
class RoutingDecision:
    candidates: list[ResolvedModel]
    mode: str
    group_name: str | None
    trace: dict[str, Any]


class RoutingEngine:
    def __init__(
        self,
        store: ControlPlaneStore,
        *,
        request_log: GatewayRequestLog | None = None,
        now: Callable[[], datetime.datetime] | None = None,
    ) -> None:
        self.store = store
        self.request_log = request_log or GatewayRequestLog(store.path)
        self.resolver = ModelResolver(store)
        self.now = now or (lambda: datetime.datetime.now(datetime.UTC))

    def decide(
        self,
        requested_model: str,
        *,
        session_key: str | None = None,
        prompt: str | None = None,
        intent: str | None = None,
        requirements: dict[str, Any] | None = None,
        health_check: Callable[[Any], bool] | None = None,
        preference: str | None = None,
        purpose: str = "chat",
    ) -> RoutingDecision:
        group_name: str | None = None
        mode = "order"
        requirements = requirements or {}
        excluded: list[dict[str, Any]] = []
        if requested_model.startswith("group/"):
            group_name = requested_model.removeprefix("group/")
            group = self.store.get_routing_group(group_name)
            if group is None:
                raise RoutingError(f"group not found: {group_name}")
            if group.get("purpose", "chat") != purpose:
                raise RoutingError(
                    "routing group purpose mismatch",
                    failure_class="invalid_request",
                    status_code=400,
                )
            weighted = self._expand_group(group, visited=(), purpose=purpose)
            mode = group["mode"]
        else:
            try:
                weighted = [
                    WeightedCandidate(model, f"{model.account_id}:{model.model_id}")
                    for model in self.resolver.candidates(requested_model, purpose=purpose)
                ]
            except ModelResolutionError as error:
                raise RoutingError(
                    str(error),
                    failure_class=error.failure_class,
                    status_code=error.status_code,
                ) from error

        before = [
            {
                "account_id": candidate.model.account_id,
                "provider": candidate.model.provider,
                "account": candidate.model.account_name,
                "model": candidate.model.model_id,
            }
            for candidate in weighted
        ]

        def exclude(candidate: WeightedCandidate, reason: str) -> None:
            excluded.append(
                {
                    "account_id": candidate.model.account_id,
                    "provider": candidate.model.provider,
                    "account": candidate.model.account_name,
                    "model": candidate.model.model_id,
                    "reason": reason,
                }
            )

        quota_ok = {id(c) for c in self._filter_quota(weighted)}
        eligible: list[WeightedCandidate] = []
        for candidate in weighted:
            if id(candidate) not in quota_ok:
                exclude(candidate, "quota")
                continue
            reason = self._constraint_reason(candidate, requirements, health_check)
            if reason is not None:
                exclude(candidate, reason)
                continue
            eligible.append(candidate)
        if not eligible:
            reasons = sorted({item["reason"] for item in excluded})
            message = "no eligible candidate"
            if reasons:
                message += f": {', '.join(reasons)}"
            raise RoutingError(message, excluded=excluded)
        ordered = self._order(eligible, mode=mode, group_name=group_name)
        preference_mode = preference
        if preference_mode is None and group_name:
            group = self.store.get_routing_group(group_name)
            preference_mode = group.get("preference") if group else None
        preference_mode = preference_mode or "none"
        if preference_mode != "none":
            ordered = self._order_preference(ordered, preference_mode)
        intent_used: str | None = None
        if group_name and (prompt or intent):
            group = self.store.get_routing_group(group_name)
            matched = None
            text = (prompt or "").casefold()
            for rule in group.get("intents", []) if group else []:
                if intent and rule["name"].casefold() == intent.casefold():
                    matched = rule
                    break
                keywords = [part for part in str(rule["keywords"]).split(",") if part]
                if prompt and any(keyword in text for keyword in keywords):
                    matched = rule
                    break
            if matched is not None:
                intent_used = matched["name"]
                wanted = matched["target"]
                ordered.sort(
                    key=lambda candidate: not (
                        candidate.target == wanted
                        or f"{candidate.model.provider}/{candidate.model.account_name}/{candidate.model.model_id}" == wanted
                        or f"{candidate.model.provider}/{candidate.model.model_id}" == wanted
                    )
                )

        scope = group_name or requested_model
        sticky = group_name is None or bool(
            self.store.get_routing_group(group_name)["sticky"]
        )
        binding_key = f"{scope}:{session_key}" if session_key else None
        if sticky and binding_key:
            bound = self.store.get_session_binding(binding_key)
            ordered.sort(key=lambda candidate: candidate.target != bound)

        selected = ordered[0]
        if binding_key:
            self.store.set_session_binding(binding_key, selected.target)

        trace = {
            "requested_model": requested_model,
            "group": group_name,
            "mode": mode,
            "session_key": session_key,
            "candidates": before,
            "eligible": [candidate.target for candidate in eligible],
            "selected": selected.target,
            "filtered_quota": sum(1 for item in excluded if item["reason"] == "quota"),
            "intent": intent_used,
            "excluded": excluded,
            "preference": {"mode": preference_mode},
        }
        return RoutingDecision(
            candidates=[candidate.model for candidate in ordered],
            mode=mode,
            group_name=group_name,
            trace=trace,
        )

    def _expand_group(
        self,
        group: dict[str, Any],
        *,
        visited: tuple[str, ...],
        purpose: str = "chat",
    ) -> list[WeightedCandidate]:
        name = group["name"]
        if name in visited:
            raise RoutingError(f"routing group cycle: {' -> '.join((*visited, name))}")
        path = (*visited, name)
        candidates: list[WeightedCandidate] = []
        for member in group["members"]:
            target = member["target"]
            weight = float(member.get("weight", 1))
            if target.startswith("group/"):
                nested_name = target.removeprefix("group/")
                nested = self.store.get_routing_group(nested_name)
                if nested is None:
                    raise RoutingError(f"group not found: {nested_name}")
                if nested.get("purpose", "chat") != purpose:
                    raise RoutingError(
                        "routing group purpose mismatch",
                        failure_class="invalid_request",
                        status_code=400,
                    )
                nested_candidates = self._expand_group(nested, visited=path, purpose=purpose)
                candidates.extend(
                    WeightedCandidate(
                        candidate.model,
                        candidate.target,
                        weight * candidate.weight,
                    )
                    for candidate in nested_candidates
                )
                continue
            try:
                models = self.resolver.candidates(target, purpose=purpose)
            except ModelResolutionError as error:
                raise RoutingError(
                    str(error),
                    failure_class=error.failure_class,
                    status_code=error.status_code,
                ) from error
            candidates.extend(
                WeightedCandidate(
                    model,
                    f"{model.account_id}:{model.model_id}",
                    weight,
                )
                for model in models
            )
        deduped: dict[str, WeightedCandidate] = {}
        for candidate in candidates:
            existing = deduped.get(candidate.target)
            if existing is None:
                deduped[candidate.target] = candidate
                continue
            # 同一个 target 可能通过多个嵌套组成员/重复成员出现；权重应累加而不是静默丢掉。
            deduped[candidate.target] = WeightedCandidate(
                existing.model,
                existing.target,
                existing.weight + candidate.weight,
            )
        return list(deduped.values())

    def _filter_quota(
        self,
        candidates: list[WeightedCandidate],
    ) -> list[WeightedCandidate]:
        snapshots = self.store.latest_quota_snapshots()
        by_account: dict[str, list[dict[str, Any]]] = {}
        for snapshot in snapshots:
            by_account.setdefault(snapshot["account_id"], []).append(snapshot)
        now = _utc_naive(self.now())
        eligible: list[WeightedCandidate] = []
        for candidate in candidates:
            account_snapshots = by_account.get(candidate.model.account_id, [])
            if any(_quota_exhausted(snapshot, now) for snapshot in account_snapshots):
                continue
            eligible.append(candidate)
        return eligible

    def _constraint_reason(
        self,
        candidate: WeightedCandidate,
        requirements: dict[str, Any],
        health_check: Callable[[Any], bool] | None,
    ) -> str | None:
        model = candidate.model
        estimated = requirements.get("estimated_tokens")
        if (
            estimated is not None
            and model.context_window is not None
            and int(estimated) > int(model.context_window)
        ):
            return "context_too_long"
        if requirements.get("requires_tools") and not model.supports_tools:
            return "missing_capability"
        if requirements.get("requires_vision") and not model.supports_vision:
            return "missing_capability"
        max_cost = requirements.get("max_cost_usd")
        if max_cost is not None:
            price = self.store.get_model_price(model.model_id)
            if price is not None:
                estimate = (
                    float(price.get("input_per_mtok") or 0)
                    + float(price.get("output_per_mtok") or 0)
                )
                if estimate > float(max_cost):
                    return "budget_exhausted"
        if requirements.get("disabled"):
            return "disabled"
        if health_check is not None and not health_check(model):
            return "cooldown"
        return None

    def _order_preference(
        self,
        candidates: list[WeightedCandidate],
        mode: str,
    ) -> list[WeightedCandidate]:
        def price(candidate: WeightedCandidate) -> float:
            price_row = self.store.get_model_price(candidate.model.model_id)
            if price_row is None:
                return float("inf")
            return float(price_row.get("input_per_mtok") or 0) + float(
                price_row.get("output_per_mtok") or 0
            )

        if mode == "cheapest":
            return sorted(candidates, key=price)
        if mode == "free":
            return sorted(candidates, key=lambda item: 0 if price(item) == 0 else 1)
        if mode == "fastest":
            latencies = self.request_log.avg_duration_by_model()
            def latency(candidate: WeightedCandidate) -> float:
                key = (
                    f"{candidate.model.provider}/{candidate.model.account_name}/"
                    f"{candidate.model.model_id}"
                )
                return latencies.get(key, float("inf"))
            return sorted(candidates, key=latency)
        return candidates

    def _order(
        self,
        candidates: list[WeightedCandidate],
        *,
        mode: str,
        group_name: str | None,
    ) -> list[WeightedCandidate]:
        ordered = list(candidates)
        if mode == "rotate":
            counter = self.store.next_routing_counter(f"group:{group_name or 'model'}")
            shift = (counter - 1) % len(ordered)
            ordered = ordered[shift:] + ordered[:shift]
        elif mode == "usage":
            usage = self.request_log.usage_by_account()
            ordered.sort(
                key=lambda item: usage.get(
                    f"{item.model.provider}/{item.model.account_name}",
                    0,
                )
            )
        elif mode in {"smart", "pace"}:
            quotas = self._account_quota(ordered)
            if mode == "smart":
                ordered.sort(key=lambda item: _smart_key(quotas.get(item.model.account_id)))
            else:
                ordered.sort(
                    key=lambda item: _pace_key(
                        quotas.get(item.model.account_id),
                        self.now(),
                    ),
                    reverse=True,
                )
        elif mode == "weight":
            counter = self.store.next_routing_counter(f"group:{group_name or 'model'}")
            # 权重是 REAL 且前端允许小数（例如 0.5 / 2.5）；直接把 weight 转 int 会把 0.5
            # 变成 1、2.9 变成 2。这里用毫权重做确定性加权轮询，避免展开超大列表。
            units = [max(1, round(float(item.weight) * 1000)) for item in ordered]
            divisor = math.gcd(*units)
            if divisor > 1:
                units = [unit // divisor for unit in units]
            cursor = (counter - 1) % sum(units)
            selected = ordered[-1]
            for item, unit in zip(ordered, units):
                if cursor < unit:
                    selected = item
                    break
                cursor -= unit
            ordered = [selected] + [item for item in ordered if item is not selected]
        return ordered

    def _account_quota(
        self,
        candidates: list[WeightedCandidate],
    ) -> dict[str, dict[str, Any]]:
        account_ids = {candidate.model.account_id for candidate in candidates}
        result: dict[str, dict[str, Any]] = {}
        for snapshot in self.store.latest_quota_snapshots():
            if snapshot["account_id"] not in account_ids:
                continue
            current = result.get(snapshot["account_id"])
            if current is None or _reset_at(snapshot) < _reset_at(current):
                result[snapshot["account_id"]] = snapshot
        return result


def _quota_exhausted(snapshot: dict[str, Any], now: datetime.datetime) -> bool:
    reset = _reset_at(snapshot)
    return float(snapshot["remaining"]) <= 0 and (reset is None or reset > now)


def _utc_naive(value: datetime.datetime) -> datetime.datetime:
    """把 aware/naive datetime 统一成 UTC naive；naive 视为已经是 UTC（兼容测试注入）。"""
    if value.tzinfo is not None:
        return value.astimezone(datetime.UTC).replace(tzinfo=None)
    return value


def _reset_at(snapshot: dict[str, Any] | None) -> datetime.datetime | None:
    if not snapshot or not snapshot.get("reset_at"):
        return None
    try:
        raw = str(snapshot["reset_at"])
        parsed = datetime.datetime.fromisoformat(
            raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        )
    except ValueError:
        return None
    # 过去这里只 replace(tzinfo=None)，会把 UTC 的 reset_at 当成本地时间比较，误差等于
    # 本地时区偏移（例如 UTC+8 会差 8 小时）。统一换算到 UTC naive。
    return _utc_naive(parsed)


def _smart_key(snapshot: dict[str, Any] | None) -> tuple[int, datetime.datetime]:
    reset = _reset_at(snapshot)
    return (0, reset) if reset is not None else (1, datetime.datetime.max)


def _pace_key(
    snapshot: dict[str, Any] | None,
    now: datetime.datetime,
) -> float:
    if snapshot is None:
        return 0
    limit = max(float(snapshot["limit_value"]), 1)
    remaining = max(float(snapshot["remaining"]), 0) / limit
    reset = _reset_at(snapshot)
    now = _utc_naive(now)
    hours = max(((reset - now).total_seconds() / 3600) if reset else 168, 1)
    return remaining / hours
