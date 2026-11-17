"""Community tests: posts, polls, replies, likes, reports, moderation."""

from __future__ import annotations

from tests.helpers import auth_headers, signup


def make_user(client, name):
    return auth_headers(signup(client, name, "correct-horse-battery"))


def make_post(client, headers, **overrides):
    payload = {"kind": "text", "title": "A post", "body": "Hello community", "tags": ["cells"]}
    payload.update(overrides)
    response = client.post("/api/v1/community/posts", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_reads_are_public_and_writes_require_auth(client):
    assert client.get("/api/v1/community/feed").status_code == 200
    assert client.get("/api/v1/community/feed").json()["posts"] == []
    assert client.get("/api/v1/community/tags").status_code == 200
    assert client.post("/api/v1/community/posts", json={"body": "x"}).status_code == 401
    assert client.post("/api/v1/community/posts/x/like").status_code == 401
    assert client.post("/api/v1/community/report", json={"targetType": "post", "targetId": "x"}).status_code == 401


def test_create_text_post_feed_filters_and_tags(client):
    author = make_user(client, "author1")
    other = make_user(client, "author2")
    first = make_post(client, author, title="Cells", body="Mitochondria are cool", tags=["#Cells", "Science!"])
    assert first["tags"] == ["cells", "science"]
    assert first["author"]["username"] == "author1"
    make_post(client, other, title="Physics", body="Forces", tags=["physics"], kind="text")

    feed = client.get("/api/v1/community/feed").json()
    assert feed["total"] == 2
    assert len(feed["posts"]) == 2

    tagged = client.get("/api/v1/community/feed?tag=cells").json()
    assert tagged["total"] == 1
    assert tagged["posts"][0]["id"] == first["id"]

    page = client.get("/api/v1/community/feed?limit=1").json()
    assert len(page["posts"]) == 1
    assert page["hasMore"] is True

    tags = client.get("/api/v1/community/tags").json()["tags"]
    assert {row["tag"] for row in tags} == {"cells", "science", "physics"}


def test_likes_replies_and_threads(client):
    author = make_user(client, "author3")
    fan = make_user(client, "fan3")
    post = make_post(client, author)

    liked = client.post(f"/api/v1/community/posts/{post['id']}/like", headers=fan)
    assert liked.status_code == 200 and liked.json() == {"liked": True, "likeCount": 1}
    unliked = client.post(f"/api/v1/community/posts/{post['id']}/like", headers=fan)
    assert unliked.json() == {"liked": False, "likeCount": 0}

    reply = client.post(
        f"/api/v1/community/posts/{post['id']}/replies", json={"body": "Nice post"}, headers=fan
    )
    assert reply.status_code == 201, reply.text
    reply_id = reply.json()["reply"]["id"]
    assert reply.json()["replyCount"] == 1

    nested = client.post(
        f"/api/v1/community/posts/{post['id']}/replies",
        json={"body": "A nested reply", "parentId": reply_id},
        headers=author,
    )
    assert nested.status_code == 201
    assert nested.json()["reply"]["parentId"] == reply_id

    detail = client.get(f"/api/v1/community/posts/{post['id']}").json()
    assert len(detail["replies"]) == 2
    assert detail["post"]["replyCount"] == 2

    reply_like = client.post(f"/api/v1/community/replies/{reply_id}/like", headers=author)
    assert reply_like.json() == {"liked": True, "likeCount": 1}

    deleted = client.delete(f"/api/v1/community/replies/{reply_id}", headers=fan)
    assert deleted.status_code == 200
    detail = client.get(f"/api/v1/community/posts/{post['id']}").json()
    # Deleting a parent removes its branch; the author still sees their own
    # removed reply, but it is out of the public thread and count.
    assert len(detail["replies"]) == 1
    assert detail["replies"][0]["status"] == "removed"
    assert detail["post"]["replyCount"] == 0


def test_poll_create_vote_and_change(client):
    author = make_user(client, "author4")
    voter = make_user(client, "voter4")
    invalid = client.post(
        "/api/v1/community/posts",
        json={"kind": "poll", "body": "Pick one", "pollOptions": ["Only one"]},
        headers=author,
    )
    assert invalid.status_code == 400

    poll = make_post(
        client, author, kind="poll", title="", body="Best cell part?",
        pollOptions=["Nucleus", "Mitochondria", "Ribosome"],
    )
    assert poll["pollVotes"] == [0, 0, 0]

    vote = client.post(
        f"/api/v1/community/posts/{poll['id']}/vote", json={"optionIndex": 1}, headers=voter
    )
    assert vote.status_code == 200
    assert vote.json()["pollVotes"] == [0, 1, 0]
    assert vote.json()["myVote"] == 1

    changed = client.post(
        f"/api/v1/community/posts/{poll['id']}/vote", json={"optionIndex": 2}, headers=voter
    )
    assert changed.json()["pollVotes"] == [0, 0, 1]
    assert changed.json()["myVote"] == 2

    bad = client.post(
        f"/api/v1/community/posts/{poll['id']}/vote", json={"optionIndex": 3}, headers=voter
    )
    assert bad.status_code == 400

    text_post = make_post(client, author)
    not_poll = client.post(
        f"/api/v1/community/posts/{text_post['id']}/vote", json={"optionIndex": 0}, headers=voter
    )
    assert not_poll.status_code == 400


def test_edit_delete_and_permissions(client):
    author = make_user(client, "author5")
    other = make_user(client, "other5")
    post = make_post(client, author)

    edited = client.patch(
        f"/api/v1/community/posts/{post['id']}",
        json={"title": "Edited", "body": "New body", "tags": ["new"]},
        headers=author,
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Edited"
    assert edited.json()["tags"] == ["new"]

    assert (
        client.patch(
            f"/api/v1/community/posts/{post['id']}", json={"body": "Hijack"}, headers=other
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/community/posts/{post['id']}", headers=other).status_code == 403
    assert client.delete(f"/api/v1/community/posts/{post['id']}", headers=author).status_code == 200

    assert client.get("/api/v1/community/feed").json()["posts"] == []
    assert client.get(f"/api/v1/community/posts/{post['id']}", headers=other).status_code == 404
    mine = client.get(f"/api/v1/community/posts/{post['id']}", headers=author)
    assert mine.status_code == 200
    assert mine.json()["post"]["status"] == "removed"


def test_reports_and_moderation(client):
    admin = make_user(client, "mod1")  # first user in a fresh DB
    author = make_user(client, "author6")
    reporter = make_user(client, "reporter6")
    post = make_post(client, author, title="Reported post")

    first = client.post(
        "/api/v1/community/report",
        json={"targetType": "post", "targetId": post["id"], "reason": "spam", "note": "Ad"},
        headers=reporter,
    )
    assert first.status_code == 201
    report_id = first.json()["id"]
    duplicate = client.post(
        "/api/v1/community/report",
        json={"targetType": "post", "targetId": post["id"], "reason": "spam"},
        headers=reporter,
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["alreadyReported"] is True

    assert client.get("/api/v1/community/moderation", headers=reporter).status_code == 403
    queue = client.get("/api/v1/community/moderation", headers=admin).json()
    assert len(queue["reports"]) == 1
    assert queue["reports"][0]["target"]["title"] == "Reported post"

    hidden = client.post(
        f"/api/v1/community/moderation/{report_id}", json={"action": "hide"}, headers=admin
    )
    assert hidden.status_code == 200
    assert client.get("/api/v1/community/feed").json()["posts"] == []
    assert client.get(f"/api/v1/community/posts/{post['id']}", headers=reporter).status_code == 404

    restore = client.post(
        f"/api/v1/community/moderation/{report_id}", json={"action": "restore"}, headers=admin
    )
    assert restore.status_code == 200
    assert len(client.get("/api/v1/community/feed").json()["posts"]) == 1

    pinned = client.post(f"/api/v1/community/posts/{post['id']}/pin", headers=admin)
    assert pinned.json()["pinned"] is True
    assert client.get("/api/v1/community/feed").json()["posts"][0]["pinned"] is True

    second = client.post(
        "/api/v1/community/report",
        json={"targetType": "post", "targetId": post["id"], "reason": "abuse"},
        headers=reporter,
    ).json()
    dismissed = client.post(
        f"/api/v1/community/moderation/{second['id']}", json={"action": "dismiss"}, headers=admin
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["report"]["status"] == "dismissed"

    assert (
        client.post(
            f"/api/v1/community/posts/{post['id']}/status",
            json={"action": "remove"},
            headers=reporter,
        ).status_code
        == 403
    )
    removed = client.post(
        f"/api/v1/community/posts/{post['id']}/status", json={"action": "remove"}, headers=admin
    )
    assert removed.status_code == 200 and removed.json()["status"] == "removed"
    assert client.get("/api/v1/community/feed").json()["posts"] == []
    restored = client.post(
        f"/api/v1/community/posts/{post['id']}/status", json={"action": "restore"}, headers=admin
    )
    assert restored.status_code == 200 and restored.json()["status"] == "visible"
    assert len(client.get("/api/v1/community/feed").json()["posts"]) == 1


def test_profile_and_badges(client):
    author = make_user(client, "profile1")
    fan = make_user(client, "profilefan")
    make_post(client, author)
    for index in range(10):
        response = client.post(
            "/api/v1/community/posts",
            json={"kind": "poll", "body": f"Poll {index}", "pollOptions": ["A", "B"]},
            headers=author,
        )
        assert response.status_code == 201
    post = make_post(client, fan, title="Reply target")
    for index in range(10):
        client.post(
            f"/api/v1/community/posts/{post['id']}/replies",
            json={"body": f"Reply {index}"},
            headers=author,
        )

    profile = client.get("/api/v1/community/profile/profile1")
    assert profile.status_code == 200
    data = profile.json()
    assert data["stats"]["posts"] == 11
    assert data["stats"]["replies"] == 10
    assert data["stats"]["polls"] == 10
    keys = {badge["key"] for badge in data["badges"]}
    assert {"first-post", "pollster", "helper", "regular"} <= keys

    missing = client.get("/api/v1/community/profile/nobody-here")
    assert missing.status_code == 404


def test_media_urls_and_tag_cleanup(client):
    author = make_user(client, "author8")
    post = make_post(
        client,
        author,
        body="With media",
        imageUrl="javascript:alert(1)",
        linkUrl="https://example.com/lesson",
        tags=["#Bad Tag!", "  spaced  "],
    )
    assert post["imageUrl"] == ""
    assert post["linkUrl"] == "https://example.com/lesson"
    assert post["tags"] == ["bad-tag", "spaced"]

    bad_link = make_post(client, author, linkUrl="ftp://example.com/x")
    assert bad_link["linkUrl"] == ""
