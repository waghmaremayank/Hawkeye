import os
import re
from urllib.parse import urlsplit

import httpx

from hawkeye.settings import MAX_BYTES, AppError


class Frigate:
    def __init__(self, transport=None):
        self.url = os.environ.get("HAWKEYE_FRIGATE_URL", "").rstrip("/")
        self.token = os.environ.get("HAWKEYE_FRIGATE_TOKEN", "")
        self.transport = transport

    def client(self):
        parts = urlsplit(self.url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise AppError("FRIGATE_NOT_CONFIGURED", "Set HAWKEYE_FRIGATE_URL to your authorized Frigate server and restart Hawkeye.", 503)
        return httpx.AsyncClient(base_url=self.url, headers={"Authorization": f"Bearer {self.token}"} if self.token else {},
                                 timeout=30, follow_redirects=False, transport=self.transport)

    async def events(self):
        try:
            async with self.client() as client:
                response = await client.get("/api/events", params={"limit": 30, "has_clip": 1})
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise ValueError("Invalid events response")
                return [{key: event.get(key) for key in ["id", "camera", "label", "start_time", "end_time"]}
                        for event in payload if isinstance(event, dict) and isinstance(event.get("id"), str)]
        except (httpx.HTTPError, ValueError) as exc:
            raise AppError("FRIGATE_UNAVAILABLE", "Could not read Frigate events. Check its address, TLS certificate, and API token, then retry.", 502) from exc

    async def download(self, event_id, target):
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", event_id) or event_id in {".", ".."}:
            raise AppError("INVALID_EVENT", "Choose an event from the Frigate event list.")
        try:
            async with self.client() as client:
                async with client.stream("GET", f"/api/events/{event_id}/clip.mp4") as response:
                    response.raise_for_status()
                    total = 0
                    with target.open("wb") as output:
                        async for chunk in response.aiter_bytes():
                            total += len(chunk)
                            if total > MAX_BYTES:
                                raise AppError("UPLOAD_LIMIT", "This Frigate clip exceeds 150 MB. Export a shorter clip.", 413)
                            output.write(chunk)
        except httpx.HTTPError as exc:
            raise AppError("FRIGATE_CLIP_FAILED", "The clip could not be downloaded. Check Frigate recording availability and retry.", 502) from exc
