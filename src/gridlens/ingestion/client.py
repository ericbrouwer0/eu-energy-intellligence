import random
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx


class EnergyClient:
    def __init__(self, base_url, client=None, sleep=time.sleep):
        self.client = client or httpx.Client(base_url=base_url, timeout=45)
        self.sleep = sleep
        self.last = {}

    def fetch(self, endpoint, params):
        elapsed = time.monotonic() - self.last.get(endpoint, -100)
        if elapsed < 31:
            self.sleep(31 - elapsed)
        for attempt in range(5):
            try:
                self.last[endpoint] = time.monotonic()
                response = self.client.get("/v2/" + endpoint, params=params)
                if response.status_code == 429 or response.status_code >= 500:
                    response.raise_for_status()
                response.raise_for_status()
                return response.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                if (
                    isinstance(error, httpx.HTTPStatusError)
                    and error.response.status_code != 429
                    and error.response.status_code < 500
                ):
                    raise
                if attempt == 4:
                    raise
                retry = (
                    error.response.headers.get("Retry-After")
                    if isinstance(error, httpx.HTTPStatusError)
                    else None
                )
                delay = min(60, 2**attempt) + random.random()
                if retry:
                    try:
                        delay = max(delay, float(retry))
                    except ValueError:
                        delay = max(
                            delay,
                            (parsedate_to_datetime(retry) - datetime.now(UTC)).total_seconds(),
                        )
                self.sleep(delay)
