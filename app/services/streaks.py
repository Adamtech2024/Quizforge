"""Normalisation and conflict-free merging for cloud-synced study streaks.

The browser owns the streak rules (days studied, milestones, days-off
rewards and freezes).  The server only needs to be a lossless, idempotent
meeting point for several devices: study days are united, rewards are merged
by id (a used reward is never un-used by a stale device) and the best/last
counters keep their highest value.  Everything here is deliberately
independent of "today" so that sync stays deterministic and testable.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

MAX_STREAK_DAYS = 5000
MAX_STREAK_REWARDS = 1000
MAX_STREAK_FREEZES = 2000
MAX_STREAK_RUN_AWARDED = 256
_MAX_COUNTER = 1_000_000

_DAY_KEY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return str(value).strip()[:limit]


def _int(value: Any, default: int = 0, *, minimum: int = 0, maximum: int = _MAX_COUNTER) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = default
    return max(minimum, min(maximum, number))


def _optional_timestamp(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if number <= 0:
        return None
    return min(number, 10**16)


def _date_key(value: Any) -> str:
    text = _text(value, 10)
    if not _DAY_KEY_RE.match(text):
        return ""
    try:
        date.fromisoformat(text)
    except ValueError:
        return ""
    return text


def _clean_reward(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    reward_id = _text(raw.get("id"), 120)
    if not reward_id:
        return None
    return {
        "id": reward_id,
        "milestone": _int(raw.get("milestone")),
        "daysOff": _int(raw.get("daysOff")),
        "colorName": _text(raw.get("colorName"), 80),
        "color": _text(raw.get("color"), 40) or "#ff9a3c",
        "earnedAt": _int(raw.get("earnedAt"), 0, maximum=10**16),
        "usedAt": _optional_timestamp(raw.get("usedAt")),
        "offFrom": _date_key(raw.get("offFrom")),
        "offTo": _date_key(raw.get("offTo")),
    }


def _reward_rank(reward: dict[str, Any]) -> tuple[int, int, int]:
    return (
        1 if reward.get("usedAt") else 0,
        int(reward.get("usedAt") or 0),
        int(reward.get("earnedAt") or 0),
    )


def _reward_sort_key(reward: dict[str, Any]) -> tuple[int, str]:
    return (-int(reward.get("earnedAt") or 0), str(reward.get("id") or ""))


def _clean_freeze(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    start = _date_key(raw.get("from"))
    end = _date_key(raw.get("to"))
    if not start or not end or start > end:
        return None
    return {
        "from": start,
        "to": end,
        "rewardId": _text(raw.get("rewardId"), 120),
        "daysOff": _int(raw.get("daysOff")),
    }


def _freeze_key(freeze: dict[str, Any]) -> str:
    if freeze.get("rewardId"):
        return "reward:" + str(freeze["rewardId"])
    return "range:" + str(freeze.get("from") or "") + "|" + str(freeze.get("to") or "")


def normalize_streak(raw: Any) -> dict[str, Any] | None:
    """Return a safe, deterministic copy of a streak state, or ``None``."""
    if not isinstance(raw, dict):
        return None

    raw_days = raw.get("days")
    if not isinstance(raw_days, list):
        raw_days = []
    days = sorted(
        {
            key
            for key in (_date_key(value) for value in raw_days[:MAX_STREAK_DAYS])
            if key
        }
    )

    rewards: dict[str, dict[str, Any]] = {}
    raw_rewards = raw.get("rewards")
    if isinstance(raw_rewards, list):
        for item in raw_rewards[:MAX_STREAK_REWARDS]:
            reward = _clean_reward(item)
            if reward is None:
                continue
            previous = rewards.get(reward["id"])
            if previous is None or _reward_rank(reward) >= _reward_rank(previous):
                rewards[reward["id"]] = reward

    freezes: dict[str, dict[str, Any]] = {}
    raw_freezes = raw.get("freezes")
    if isinstance(raw_freezes, list):
        for item in raw_freezes[:MAX_STREAK_FREEZES]:
            freeze = _clean_freeze(item)
            if freeze is not None:
                freezes[_freeze_key(freeze)] = freeze

    raw_run_awarded = raw.get("runAwarded")
    if not isinstance(raw_run_awarded, list):
        raw_run_awarded = []
    run_awarded = sorted(
        {
            milestone
            for milestone in (
                _int(value, -1, minimum=-1)
                for value in raw_run_awarded[:MAX_STREAK_RUN_AWARDED]
            )
            if milestone > 0
        }
    )

    return {
        "days": days,
        "rewards": sorted(rewards.values(), key=_reward_sort_key),
        "freezes": sorted(
            freezes.values(),
            key=lambda f: (f["from"], f["to"], f["rewardId"]),
        ),
        "runAwarded": run_awarded,
        "lastStreak": _int(raw.get("lastStreak")),
        "best": _int(raw.get("best")),
    }


def merge_streaks(existing: Any, incoming: Any) -> dict[str, Any] | None:
    """Merge two streak states without losing progress from either device."""
    left = normalize_streak(existing)
    right = normalize_streak(incoming)
    if left is None:
        return right
    if right is None:
        return left

    # ``normalize_streak`` already resolved conflicts within each side.  Merge
    # the two canonical copies, keeping a used reward over an unused copy.
    rewards: dict[str, dict[str, Any]] = {r["id"]: r for r in left["rewards"]}
    for reward in right["rewards"]:
        previous = rewards.get(reward["id"])
        if previous is None or _reward_rank(reward) >= _reward_rank(previous):
            rewards[reward["id"]] = reward

    freezes: dict[str, dict[str, Any]] = {_freeze_key(f): f for f in left["freezes"]}
    for freeze in right["freezes"]:
        freezes[_freeze_key(freeze)] = freeze

    return {
        "days": sorted(set(left["days"]) | set(right["days"])),
        "rewards": sorted(rewards.values(), key=_reward_sort_key),
        "freezes": sorted(
            freezes.values(),
            key=lambda f: (f["from"], f["to"], f["rewardId"]),
        ),
        "runAwarded": sorted(set(left["runAwarded"]) | set(right["runAwarded"])),
        "lastStreak": max(left["lastStreak"], right["lastStreak"]),
        "best": max(left["best"], right["best"]),
    }
