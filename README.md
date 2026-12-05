# tiktok-live-discord

[![License: MIT](https://img.shields.io/github/license/1322monitors/tiktok-live-discord?style=flat-square&color=blue)](LICENSE) [![CI](https://github.com/1322monitors/tiktok-live-discord/actions/workflows/ci.yml/badge.svg)](https://github.com/1322monitors/tiktok-live-discord/actions/workflows/ci.yml) [![Built for 1322.io](https://img.shields.io/badge/built%20for-1322.io-3b82f6?style=flat-square)](https://1322.io/docs/tiktok)

tiktok-live-discord is maintained by 1322 Monitors ([1322.io](https://1322.io)): real-time feeds for X, Truth Social, Instagram, YouTube, TikTok, Binance Square, FOMO and news, each on its own WebSocket.

It is about 240 lines of Python that read your own 1322 TikTok WebSocket feed and post a Discord alert when a creator you track goes live, with an optional role ping. When the LIVE ends, it edits that same message to say so: the start and the end carry the same `room_id`, so the alert it opened is the one it closes, instead of a stale "LIVE now" card. It can post new videos, photo posts, carousels and reposts too.

Go-lives, uploads and reposts arrive on the feed sub-second from the moment they go live or public. A live end follows once it is confirmed. You do not need a TikTok developer app.

- TikTok quick start: https://1322.io/docs/tiktok
- Get notified when a TikTok creator goes live: https://1322.io/track/tiktok-live-alerts
- TikTok Discord bot: https://1322.io/blog/tiktok-to-discord-bot
- Full payload reference: https://1322.io/docs

## Do you need this?

Every 1322 TikTok plan includes delivery by the 1322 TikTok Discord bot, and alerts can also go to Telegram with no code. Telegram and signed webhooks depend on account configuration and enabled features.

The bot posts a second card when a LIVE ends. Use this relay when you want the go-live alert itself edited when the LIVE ends, your own message format, a thread, or a webhook instead of a bot.

## What you need

- A 1322 TikTok plan (from $200/month for 5 creators) **with the TikTok WebSocket add-on (+$100/month)**. The relay reads the TikTok WebSocket, and a TikTok plan does not include it unless you add it. TikTok bought in the Creator Pack includes it. Prices: https://1322.io/pricing
- Python 3.10+ and a Discord channel webhook.

A one-day evaluation is available on request, reviewed by the team, no card: https://1322.io/trial

## Run

```bash
pip install -r requirements.txt          # Python 3.10+
cp .env.example .env                     # then fill it in
set -a; . ./.env; set +a
python main.py
```

| Variable | Value |
|---|---|
| `DISCORD_WEBHOOK_URL` | Server Settings > Integrations > Webhooks > New Webhook > Copy Webhook URL. Add `?thread_id=<id>` to post into a thread. |
| `TIKTOK_WS_KEY` | Your TikTok **WebSocket key** from the API access page. It is a separate key from the API key. |
| `TIKTOK_WS_PATH` | Your stream path, an opaque `/ws/<32 hex>` value from `GET https://tiktok.1322.io/v1/ws/status` (`path`) |
| `TIKTOK_API_KEY` | Instead of `TIKTOK_WS_PATH`: your API key. The relay reads the path from `GET /v1/ws/status` once at startup. |
| `DISCORD_ROLE_ID` | Optional. A role to ping when a creator goes live. |
| `POST_UPLOADS`, `POST_REPOSTS` | Optional. `1` also posts uploads (default on) and reposts (default off). |

Add creators by @username or `sec_uid` in your 1322 dashboard or over REST (`POST /v1/track`; see the [quick start](https://1322.io/docs/tiktok)).

## How it works

1. Connects to `wss://tiktok.1322.io/ws/<32 hex>` with the WebSocket key in the `X-WS-Key` header. TikTok has no query-string key, and the API key on the stream returns `401`.
2. `tiktok.live.started`: posts "@creator is LIVE on TikTok" with a link to the creator, pings the role if you set one, and remembers the message under `object.room_id`.
3. `tiktok.live.ended`: sent once the end is confirmed, with the same `room_id`. The relay edits the go-live message to "@creator was LIVE on TikTok". If the relay was not running when that LIVE started, it posts a short "ended" message instead.
4. `tiktok.upload.created` (`object.kind` is `video`, `photo` or `carousel`) and, if enabled, `tiktok.repost.created` (`object.original_author` is an object): posts an embed with the description, link and cover.
5. `tiktok.media.ready` repeats the `event_id` of an upload that was already announced, with a signed file URL. It is not a new post, so the relay skips it.
6. Dedupes on `event_id` and reconnects with exponential backoff (1 s, 2 s, 4 s ... capped at 30 s). Delivery is live only: nothing is queued while the relay is offline.

Example `tiktok.live.started` frame (schema `1322.tiktok.event.v1`; field list in the [reference](https://1322.io/docs)):

```json
{
  "schema": "1322.tiktok.event.v1",
  "event_id": "01J9Z8QX4T7C2V1M0K3R5B6N7R",
  "type": "tiktok.live.started",
  "platform": "tiktok",
  "account": { "username": "examplecreator", "display_name": "Example Creator", "sec_uid": "MS4wLjABAAAA-example" },
  "object": { "room_id": "7400000000000000000" },
  "occurred_at": null,
  "observed_at": "2026-10-15T18:00:01Z",
  "delivery": { "mode": "live_only" }
}
```

`occurred_at` is null on reposts and LIVE frames, so the relay timestamps those with `observed_at`.

## Notes

- Handshake errors come before the upgrade: `401` wrong or missing key, `403` expired account or WebSocket disabled, `404` wrong path, `429` connection limit (up to 16 connections per account and 8 per IP).
- Discord rate limits: the relay sends one request at a time and waits out a `429` for the time Discord asks. Discord's own delivery adds its own time on top of the feed.
- Mentions: descriptions are other people's text, so every message sets `allowed_mentions` to ping nobody except the role you configure.
- Run it on your own server. Your keys are private, and the 1322 API is not built for browser (CORS) requests.
- License: TikTok plans cover individual or internal monitoring use. Commercial resale, public-facing platforms, automated redistribution and enterprise deployment need a separate agreement, so ask the team before you post into a public community server.
- Tests: `pip install pytest && python -m pytest -q` runs the formatting and routing tests offline.

## Related

- [1322-python](https://github.com/1322monitors/1322-python): async Python client with typed events for every 1322 source
- [youtube-discord-relay](https://github.com/1322monitors/youtube-discord-relay): the same idea for YouTube uploads
- [social-monitor-examples](https://github.com/1322monitors/social-monitor-examples): minimal consumers, one folder per source

## License

MIT, see [LICENSE](LICENSE).
