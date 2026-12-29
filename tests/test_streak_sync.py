"""Study streak cloud sync: persistence, privacy, merge and client wiring."""

from __future__ import annotations

from pathlib import Path

from app.services.streaks import merge_streaks, normalize_streak
from tests.helpers import auth_headers, signup

ROOT = Path(__file__).resolve().parent.parent


def _reward(reward_id="sr-7-1-a", milestone=7, days_off=3, earned_at=1_700_000_000_000, **extra):
    reward = {
        "id": reward_id,
        "milestone": milestone,
        "daysOff": days_off,
        "colorName": "Normal fire",
        "color": "#ff9a3c",
        "earnedAt": earned_at,
        "usedAt": None,
        "offFrom": "",
        "offTo": "",
    }
    reward.update(extra)
    return reward


def _streak(**overrides):
    state = {
        "days": ["2026-12-26", "2026-12-27"],
        "rewards": [_reward()],
        "freezes": [],
        "runAwarded": [7],
        "lastStreak": 2,
        "best": 2,
    }
    state.update(overrides)
    return state


def test_streak_syncs_to_cloud_and_is_private(client):
    response = signup(client, "streaker")
    headers = auth_headers(response)
    streak = _streak()

    synced = client.post("/api/v1/sync", headers=headers, json={"streak": streak})
    assert synced.status_code == 200, synced.text
    body = synced.json()
    assert body["streak"]["days"] == ["2026-12-26", "2026-12-27"]
    assert body["streak"]["rewards"][0]["id"] == "sr-7-1-a"
    assert body["streak"]["best"] == 2

    owner_view = client.get("/api/v1/users/streaker", headers=headers)
    assert owner_view.status_code == 200
    stored = owner_view.json()["storage"]["streak"]
    assert stored["days"] == ["2026-12-26", "2026-12-27"]
    assert stored["runAwarded"] == [7]
    assert stored["best"] == 2

    client.cookies.clear()
    anonymous_view = client.get("/api/v1/users/streaker").json()
    assert "streak" not in anonymous_view["storage"]


def test_streak_sync_merges_devices_instead_of_overwriting(client):
    response = signup(client, "twodevices")
    headers = auth_headers(response)
    first = _streak(
        days=["2026-12-26", "2026-12-27"],
        rewards=[
            _reward("sr-7-1-a", usedAt=1_700_000_500_000, offFrom="2026-12-28", offTo="2026-12-30"),
            _reward("sr-14-1-b", milestone=14, days_off=7, earned_at=1_700_000_100_000,
                    usedAt=1_700_000_600_000, offFrom="2026-12-31", offTo="2027-01-06"),
        ],
        freezes=[
            {"from": "2026-12-28", "to": "2026-12-30", "rewardId": "sr-7-1-a", "daysOff": 3},
            {"from": "2026-12-31", "to": "2027-01-06", "rewardId": "sr-14-1-b", "daysOff": 7},
        ],
        runAwarded=[7, 14],
        lastStreak=4,
        best=9,
    )
    assert client.post("/api/v1/sync", headers=headers, json={"streak": first}).status_code == 200

    # A stale second device: missing the 27th, still has the old 7-day reward
    # unused, has earned a new 21-day reward and studied on the 28th.
    stale = _streak(
        days=["2026-12-26", "2026-12-28"],
        rewards=[
            _reward("sr-7-1-a"),
            _reward("sr-21-1-c", milestone=21, days_off=10, earned_at=1_700_000_200_000),
        ],
        runAwarded=[7, 21],
        lastStreak=4,
        best=5,
    )
    merged = client.post("/api/v1/sync", headers=headers, json={"streak": stale}).json()["streak"]

    assert merged["days"] == ["2026-12-26", "2026-12-27", "2026-12-28"]
    assert merged["best"] == 9 and merged["lastStreak"] == 4
    assert merged["runAwarded"] == [7, 14, 21]
    rewards = {reward["id"]: reward for reward in merged["rewards"]}
    assert set(rewards) == {"sr-7-1-a", "sr-14-1-b", "sr-21-1-c"}
    # The stale unused copy must not undo the first device's used reward.
    assert rewards["sr-7-1-a"]["usedAt"] == 1_700_000_500_000
    assert rewards["sr-7-1-a"]["offFrom"] == "2026-12-28"
    assert len(merged["freezes"]) == 2

    # Syncing is idempotent and a sync without streak data keeps it intact.
    again = client.post("/api/v1/sync", headers=headers, json={"streak": merged}).json()["streak"]
    assert again == merged
    client.post("/api/v1/sync", headers=headers, json={"scores": [100]})
    stored = client.get("/api/v1/users/twodevices", headers=headers).json()["storage"]["streak"]
    assert stored == merged


def test_streak_normalisation_handles_malformed_and_untrusted_data():
    assert normalize_streak("not-a-dict") is None
    cleaned = normalize_streak(
        {
            "days": ["2026-12-27", "bad", "2026-12-27", "2026-13-40"],
            "rewards": [
                {"id": "", "milestone": 7},
                _reward(color="<script>", colorName="x" * 200),
                "nope",
            ],
            "freezes": [
                {"from": "2026-12-30", "to": "2026-12-28"},
                {"from": "2026-12-28", "to": "2026-12-30", "rewardId": "sr-7-1-a", "daysOff": 3},
            ],
            "runAwarded": [14, "7", 14, "bad", -5],
            "lastStreak": -4,
            "best": "12",
        }
    )
    assert cleaned["days"] == ["2026-12-27"]
    assert [reward["id"] for reward in cleaned["rewards"]] == ["sr-7-1-a"]
    assert len(cleaned["rewards"][0]["color"]) <= 40
    assert cleaned["freezes"] == [
        {"from": "2026-12-28", "to": "2026-12-30", "rewardId": "sr-7-1-a", "daysOff": 3}
    ]
    assert cleaned["runAwarded"] == [7, 14]
    assert cleaned["lastStreak"] == 0 and cleaned["best"] == 12

    # Existing streak survives a malformed or non-dict incoming value.
    previous = _streak()
    assert merge_streaks(previous, "bad") == normalize_streak(previous)
    assert merge_streaks(None, previous) == normalize_streak(previous)


def test_client_sends_merges_and_renders_cloud_streaks():
    js = (ROOT / "website" / "static" / "js" / "app.js").read_text()
    assert "const streak=DB.get('streak')||null;" in js
    assert "body:JSON.stringify({user,quizzes,attempts,scores,activity,progress,likes,kv,streak,ts:Date.now()})" in js
    assert "if(d&&d.streak&&typeof d.streak==='object')qfApplyCloudStreak(d.streak);" in js
    assert "if(cloudStorage.streak&&typeof cloudStorage.streak==='object')" in js
    assert "function qfStreakMerge(local, cloud)" in js
    assert "function qfApplyCloudStreak(cloud)" in js
    assert "if(cUsed !== pUsed) return cUsed > pUsed;" in js
    assert "if(activeView === 'dashboard') renderStreakCard();" in js
