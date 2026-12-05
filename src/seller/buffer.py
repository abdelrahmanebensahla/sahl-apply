"""Queues the week's post drafts in Buffer through its API (api.buffer.com, GraphQL), at 14:00 UTC on each draft's date.

Buffer publishes through each network's official API, which LinkedIn and X allow. Only the vetted topic bank and the
database's own numbers are ever posted (content.py)."""

from __future__ import annotations

import httpx

from seller.config import Settings

URL = "https://api.buffer.com"
MUTATION = """mutation Create($input: CreatePostInput!) {
  createPost(input: $input) { ... on PostActionSuccess { post { id } } ... on MutationError { message } }
}"""


class BufferError(Exception):
    pass


def queue(settings: Settings, rows: list[dict[str, str]], client: httpx.Client | None = None) -> list[str]:
    """One post per draft per configured channel. Returns Buffer's post ids."""
    if not settings.buffer_key or not settings.buffer_channels:
        raise BufferError("BUFFER_API_KEY and BUFFER_CHANNEL_IDS are needed to queue posts")
    texts = list(dict.fromkeys((row["date"], row["text"]) for row in rows))  # the CSV has a row per network; Buffer gets each text once per channel
    http = client or httpx.Client(timeout=30)
    ids = []
    for day, text in texts:
        for channel in settings.buffer_channels:
            payload = {"query": MUTATION, "variables": {"input": {
                "text": text, "channelId": channel, "schedulingType": "automatic", "mode": "customScheduled", "dueAt": f"{day}T14:00:00Z",
            }}}
            response = http.post(URL, json=payload, headers={"Authorization": f"Bearer {settings.buffer_key}"})
            response.raise_for_status()
            body = response.json()
            result = (body.get("data") or {}).get("createPost") or {}
            if "post" not in result:
                raise BufferError(result.get("message") or str(body.get("errors") or body)[:300])
            ids.append(result["post"]["id"])
    return ids
