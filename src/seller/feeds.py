"""Read public RSS 2.0, Atom and JSON Feed documents into plain items. Used for prospect sourcing and for monitoring."""

from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

import httpx

USER_AGENT = "sahl-apply-feed-reader/0.1"
TAG = re.compile(r"<[^>]+>")
BREAK = re.compile(r"<\s*(br|/p|p|/li|li|/div)\b[^>]*>", re.I)


@dataclass(frozen=True)
class Item:
    id: str
    url: str
    title: str
    text: str          # plain text, tags stripped, line breaks kept
    author: str
    published: str


def plain(fragment: str) -> str:
    """HTML to plain text, keeping paragraph breaks."""
    text = BREAK.sub("\n", fragment or "")
    text = html.unescape(TAG.sub("", text))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def parse(body: str) -> list[Item]:
    body = body.lstrip("﻿ \n\r\t")
    if body.startswith("{"):
        return _json_feed(json.loads(body))
    return _xml_feed(ET.fromstring(body))


def _json_feed(doc: dict) -> list[Item]:
    out = []
    for raw in doc.get("items", []):
        author = raw.get("author") or (raw.get("authors") or [{}])[0]
        out.append(Item(
            id=str(raw.get("id") or raw.get("url") or ""), url=str(raw.get("url") or ""), title=str(raw.get("title") or ""),
            text=plain(raw.get("content_html") or "") or str(raw.get("content_text") or ""),
            author=str(author.get("name", "") if isinstance(author, dict) else author), published=str(raw.get("date_published") or ""),
        ))
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(node: ET.Element, *names: str) -> str:
    for child in node:
        if _local(child.tag) in names:
            if _local(child.tag) == "link" and child.get("href"):
                return child.get("href", "")
            if _local(child.tag) == "author" and len(child):
                return _child(child, "name")
            return (child.text or "").strip()
    return ""


def _xml_feed(root: ET.Element) -> list[Item]:
    entries = [n for n in root.iter() if _local(n.tag) in ("item", "entry")]
    out = []
    for node in entries:
        url = _child(node, "link")
        out.append(Item(
            id=_child(node, "guid", "id") or url, url=url, title=html.unescape(_child(node, "title")),
            text=plain(_child(node, "description", "content", "summary")), author=_child(node, "creator", "author"),
            published=_child(node, "pubDate", "published", "updated"),
        ))
    return out


def fetch(url: str, client: httpx.Client | None = None) -> list[Item]:
    owned = client is None
    client = client or httpx.Client(timeout=30, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        response = client.get(url)
        response.raise_for_status()
        return parse(response.text)
    finally:
        if owned:
            client.close()
