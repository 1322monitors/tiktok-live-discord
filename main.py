# TikTok go-live -> Discord relay for your own 1322 TikTok WebSocket feed.
# Docs: https://1322.io/docs/tiktok
# pip install -r requirements.txt   (Python 3.10+)
import asyncio
import json
import os
from collections import OrderedDict
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp
from websockets.asyncio.client import connect

WS_STATUS_URL = "https://tiktok.1322.io/v1/ws/status"

WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")
# TikTok uses two separate keys. The WebSocket key goes in the X-WS-Key header
# (there is no query-string key); the API key is only for REST.
WS_KEY = os.environ.get("TIKTOK_WS_KEY", "")
WS_PATH = os.environ.get("TIKTOK_WS_PATH", "")  # /ws/<32 hex>; or set TIKTOK_API_KEY
API_KEY = os.environ.get("TIKTOK_API_KEY", "")
ROLE_ID = os.environ.get("DISCORD_ROLE_ID", "").strip()  # optional role to ping on go-live
POST_UPLOADS = os.environ.get("POST_UPLOADS", "1") != "0"
POST_REPOSTS = os.environ.get("POST_REPOSTS", "0") != "0"

LIVE_RED = 0xFE2C55
ENDED_GREY = 0x808080
UPLOAD_TEAL = 0x25F4EE


class Recent(OrderedDict):
    """A small LRU map: remembers the last `limit` keys."""

    def __init__(self, limit=1000):
        super().__init__()
        self.limit = limit

    def put(self, key, value):
        self[key] = value
        self.move_to_end(key)
        while len(self) > self.limit:
            self.popitem(last=False)


def clip(text, limit):
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def drop_empty(d):
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def creator(event):
    return (event.get("account") or {}).get("username") or "a tracked creator"


def profile_url(username):
    return f"https://www.tiktok.com/@{username}"


def live_started_payload(event):
    """The go-live alert. `object.room_id` identifies the session."""
    user = creator(event)
    obj = event.get("object") or {}
    embed = drop_empty(
        {
            "title": f"@{user} is LIVE on TikTok",
            "url": obj.get("url") or profile_url(user),
            "color": LIVE_RED,
            "author": drop_empty({"name": (event.get("account") or {}).get("display_name")}),
            "footer": {"text": f"room {obj.get('room_id', '?')}"},
            "timestamp": event.get("observed_at"),
        }
    )
    content = f"@{user} went live"
    allowed = {"parse": []}  # never ping anyone except the configured role
    if ROLE_ID:
        content = f"<@&{ROLE_ID}> {content}"
        allowed["roles"] = [ROLE_ID]
    return {"content": content, "embeds": [embed], "allowed_mentions": allowed}


def live_ended_embed(started_embed, event):
    """Turns the go-live embed into an "ended" one when the end is confirmed."""
    user = creator(event)
    embed = dict(started_embed or {"url": profile_url(user)})
    embed["title"] = f"@{user} was LIVE on TikTok"
    embed["color"] = ENDED_GREY
    embed["description"] = "The LIVE has ended."
    embed["timestamp"] = event.get("observed_at")
    return drop_empty(embed)


def upload_payload(event):
    """A new video, photo post or carousel (`object.kind`), or a repost."""
    user = creator(event)
    obj = event.get("object") or {}
    if event.get("type") == "tiktok.repost.created":
        original = (obj.get("original_author") or {}).get("username")  # an object, not a string
        title = f"@{user} reposted @{original}" if original else f"@{user} reposted a video"
    else:
        title = f"New {obj.get('kind') or 'video'} from @{user}"
    images = obj.get("image_urls") or []
    embed = drop_empty(
        {
            "title": clip(title, 256),
            "url": obj.get("url"),
            "description": clip(obj.get("description"), 4096),
            "color": UPLOAD_TEAL,
            "image": drop_empty({"url": obj.get("cover_url") or (images[0] if images else None)}),
            "timestamp": event.get("occurred_at") or event.get("observed_at"),
        }
    )
    return {"embeds": [embed], "allowed_mentions": {"parse": []}}


def webhook_url(base, message_id=None, wait=False):
    """The webhook URL for a new message (`?wait=true` returns it) or for editing one."""
    parts = urlsplit(base)
    path = parts.path.rstrip("/")
    if message_id:
        path += f"/messages/{message_id}"
    query = dict(parse_qsl(parts.query))  # keeps thread_id if the webhook posts into a thread
    if wait:
        query["wait"] = "true"
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), ""))


async def discord(session, method, url, payload):
    """Send one request to the Discord webhook, waiting out 429 rate limits."""
    for _ in range(5):
        async with session.request(method, url, json=payload) as resp:
            if resp.status == 429:
                body = await resp.json(content_type=None)
                await asyncio.sleep(float(body.get("retry_after", 1)))
                continue
            if resp.status >= 400:
                print(f"discord {method} failed: HTTP {resp.status} {await resp.text()}")
                return None
            return await resp.json(content_type=None) if resp.status != 204 else None
    return None


async def deliver(session, queue):
    """Posts go-lives, uploads and reposts in order; edits the go-live post when the LIVE ends."""
    lives = Recent()  # room_id -> (message_id, embed)
    while True:
        event = await queue.get()
        kind = event.get("type")
        room_id = (event.get("object") or {}).get("room_id")
        if kind == "tiktok.live.started":
            payload = live_started_payload(event)
            sent = await discord(session, "POST", webhook_url(WEBHOOK_URL, wait=True), payload)
            if sent and room_id:
                lives.put(room_id, (sent["id"], payload["embeds"][0]))
        elif kind == "tiktok.live.ended":
            # Sent once the end is confirmed, with the same room_id as the start.
            known = lives.pop(room_id, None) if room_id else None
            if known:
                message_id, started = known
                await discord(session, "PATCH", webhook_url(WEBHOOK_URL, message_id), {"embeds": [live_ended_embed(started, event)]})
            else:  # the relay was not running when this LIVE started
                payload = {"embeds": [live_ended_embed(None, event)], "allowed_mentions": {"parse": []}}
                await discord(session, "POST", webhook_url(WEBHOOK_URL), payload)
        elif kind in ("tiktok.upload.created", "tiktok.repost.created"):
            await discord(session, "POST", webhook_url(WEBHOOK_URL), upload_payload(event))


def accept(event, seen):
    """True if this frame should go to Discord. Dedupes on (event_id, type)."""
    kind = event.get("type") or ""
    if kind == "tiktok.media.ready":
        # Repeats the event_id of an upload already announced, with its file. Not a new post.
        return False
    wanted = {"tiktok.live.started", "tiktok.live.ended"}
    if POST_UPLOADS:
        wanted.add("tiktok.upload.created")
    if POST_REPOSTS:
        wanted.add("tiktok.repost.created")
    if kind not in wanted:
        return False
    key = (event.get("event_id"), kind)
    if key[0]:
        if key in seen:
            return False
        seen.put(key, True)
    return True


async def stream_url(session):
    path = WS_PATH
    if not path and API_KEY:
        # A REST call, so it takes the API key; the stream itself takes the WS key.
        async with session.get(WS_STATUS_URL, headers={"X-API-Key": API_KEY}) as resp:
            resp.raise_for_status()
            path = (await resp.json()).get("path", "")
    if not path:
        raise SystemExit("set TIKTOK_WS_PATH, or TIKTOK_API_KEY to read it from GET /v1/ws/status")
    return "wss://tiktok.1322.io/" + path.strip("/")


async def main():
    if not WEBHOOK_URL:
        raise SystemExit("set DISCORD_WEBHOOK_URL (Server Settings > Integrations > Webhooks)")
    if not WS_KEY:
        raise SystemExit("set TIKTOK_WS_KEY: the WebSocket key from the API access page, not the API key")
    queue = asyncio.Queue()
    seen = Recent(5000)
    async with aiohttp.ClientSession() as session:
        url = await stream_url(session)
        worker = asyncio.create_task(deliver(session, queue))
        backoff = 1
        try:
            while True:
                try:
                    async with connect(url, additional_headers={"X-WS-Key": WS_KEY}) as ws:
                        print("connected: tiktok feed")
                        backoff = 1
                        async for raw in ws:
                            try:
                                event = json.loads(raw)
                            except ValueError:
                                continue
                            if isinstance(event, dict) and accept(event, seen):
                                queue.put_nowait(event)
                except Exception as exc:  # 401 wrong key, 404 wrong path, 429 too many connections, drops
                    print(f"disconnected ({exc}); retrying in {backoff}s")
                # Delivery is live only: nothing is queued while you are disconnected.
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
        finally:
            worker.cancel()


if __name__ == "__main__":
    asyncio.run(main())
