"""Offline tests for the message formatting and routing in main.py (no network)."""

import main

ACCOUNT = {"username": "examplecreator", "display_name": "Example Creator", "sec_uid": "MS4wLjABAAAA-example"}
LIVE_STARTED = {
    "schema": "1322.tiktok.event.v1",
    "event_id": "01J9Z8QX4T7C2V1M0K3R5B6N7R",
    "type": "tiktok.live.started",
    "platform": "tiktok",
    "account": ACCOUNT,
    "object": {"room_id": "7400000000000000000"},
    "occurred_at": None,
    "observed_at": "2026-10-15T18:00:01Z",
}
LIVE_ENDED = {**LIVE_STARTED, "event_id": "01J9Z8QX4T7C2V1M0K3R5B6N7S", "type": "tiktok.live.ended", "observed_at": "2026-10-15T19:12:40Z"}
UPLOAD = {
    "schema": "1322.tiktok.event.v1",
    "event_id": "01J9Z8QX4T7C2V1M0K3R5B6N7P",
    "type": "tiktok.upload.created",
    "platform": "tiktok",
    "account": ACCOUNT,
    "object": {
        "video_id": "7300000000000000000",
        "url": "https://www.tiktok.com/@examplecreator/video/7300000000000000000",
        "kind": "video",
        "description": "studio day @friendcreator #launch",
        "cover_url": "https://example.com/cover.jpg",
    },
    "occurred_at": "2026-10-15T14:03:11Z",
    "observed_at": "2026-10-15T14:03:12Z",
}


def test_live_started_links_the_creator_and_names_the_room(monkeypatch):
    monkeypatch.setattr(main, "ROLE_ID", "")
    payload = main.live_started_payload(LIVE_STARTED)
    embed = payload["embeds"][0]
    assert embed["title"] == "@examplecreator is LIVE on TikTok"
    assert embed["url"] == "https://www.tiktok.com/@examplecreator"
    assert embed["footer"] == {"text": "room 7400000000000000000"}
    assert payload["allowed_mentions"] == {"parse": []}


def test_role_ping_only_for_the_configured_role(monkeypatch):
    monkeypatch.setattr(main, "ROLE_ID", "123456789012345678")
    payload = main.live_started_payload(LIVE_STARTED)
    assert payload["content"].startswith("<@&123456789012345678> ")
    assert payload["allowed_mentions"] == {"parse": [], "roles": ["123456789012345678"]}


def test_live_ended_rewrites_the_started_embed():
    started = main.live_started_payload(LIVE_STARTED)["embeds"][0]
    ended = main.live_ended_embed(started, LIVE_ENDED)
    assert ended["title"] == "@examplecreator was LIVE on TikTok"
    assert ended["color"] == main.ENDED_GREY
    assert ended["footer"] == started["footer"]  # same room
    assert ended["timestamp"] == "2026-10-15T19:12:40Z"
    assert started["title"].endswith("is LIVE on TikTok")  # the original is not mutated


def test_live_ended_without_a_known_start_still_links_the_profile():
    ended = main.live_ended_embed(None, LIVE_ENDED)
    assert ended["url"] == "https://www.tiktok.com/@examplecreator"


def test_upload_and_repost_payloads():
    embed = main.upload_payload(UPLOAD)["embeds"][0]
    assert embed["title"] == "New video from @examplecreator"
    assert embed["image"] == {"url": "https://example.com/cover.jpg"}
    assert embed["timestamp"] == "2026-10-15T14:03:11Z"
    repost = {
        **UPLOAD,
        "type": "tiktok.repost.created",
        "object": {"url": "https://www.tiktok.com/@othercreator/video/7300000000000000001", "original_author": {"username": "othercreator"}},
        "occurred_at": None,
    }
    embed = main.upload_payload(repost)["embeds"][0]
    assert embed["title"] == "@examplecreator reposted @othercreator"
    assert embed["timestamp"] == "2026-10-15T14:03:12Z"  # occurred_at is null on reposts


def test_accept_dedupes_and_skips_media_ready(monkeypatch):
    monkeypatch.setattr(main, "POST_UPLOADS", True)
    monkeypatch.setattr(main, "POST_REPOSTS", False)
    seen = main.Recent()
    assert main.accept(LIVE_STARTED, seen) is True
    assert main.accept(LIVE_STARTED, seen) is False
    assert main.accept(LIVE_ENDED, seen) is True
    assert main.accept(UPLOAD, seen) is True
    media_ready = {"schema": "1322.tiktok.media.v1", "event_id": UPLOAD["event_id"], "type": "tiktok.media.ready", "object": {}}
    assert main.accept(media_ready, seen) is False
    assert main.accept({**UPLOAD, "event_id": "x1", "type": "tiktok.repost.created"}, seen) is False
