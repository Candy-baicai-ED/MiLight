"""Serialized by the UI's single network worker. Recovery probes are read-only."""

import time
from dataclasses import dataclass

from transport import Cloud, Lan, validate


@dataclass(frozen=True)
class Result:
    channel: str
    values: dict


class Controller:
    def __init__(self, name, *, clock=time.monotonic, lan_factory=Lan, cloud=None):
        self.name = name
        self.clock = clock
        self.lan_factory = lan_factory
        self.cloud = cloud
        self.endpoint = None
        self.lan = None
        self.failures = 0
        self.retry_at = 0
        self.rediscover_at = 0

    def _initialize(self):
        cloud = self.cloud or Cloud(self.name)
        cached = cloud.cache.load()
        self.endpoint = cached or cloud.discover()
        self.cloud = cloud
        if not cached:
            cloud.cache.save(self.endpoint)

    def _failed(self):
        self.lan = None
        self.failures += 1
        self.retry_at = self.clock() + min(60, 8 * 2 ** min(3, self.failures - 1))

    def _probe(self):
        # Try the cached address even when the Internet is down.
        if self.endpoint.usable:
            try:
                self.lan = self.lan_factory(self.endpoint)
                return self.lan.read()
            except Exception:
                if not self.failures or self.clock() < self.rediscover_at:
                    raise
        elif not self.failures or self.clock() < self.rediscover_at:
            raise ConnectionError()

        # Refresh stale DHCP addresses/tokens without changing device identity.
        self.rediscover_at = self.clock() + 60
        latest = self.cloud.discover()
        if (
            latest.did != self.endpoint.did
            or not latest.usable
            or latest == self.endpoint
        ):
            raise ConnectionError()
        self.lan = self.lan_factory(latest)
        state = self.lan.read()
        self.endpoint = latest
        self.cloud.cache.save(latest)
        return state

    def read(self):
        if self.endpoint is None:
            self._initialize()
        if self.clock() >= self.retry_at:
            try:
                state = self.lan.read() if self.lan else self._probe()
                self.failures = 0
                return Result("局域网", state)
            except Exception:
                self._failed()
        return Result("云端", self.cloud.read(self.endpoint.did))

    def apply(self, changes):
        validate(changes)
        if self.endpoint is None:
            self.read()
        if self.lan:
            try:
                self.lan.write(changes)
                return Result("局域网", changes)
            except Exception:
                self._failed()
                # A dropped reply need not mean a dropped write. Compare first,
                # and never send a toggle or replay the entire previous state.
                state = self.cloud.read(self.endpoint.did)
                missing = {k: v for k, v in changes.items() if state[k] != v}
                if missing:
                    self.cloud.write(self.endpoint.did, missing)
                return Result("云端", {**state, **changes})
        self.cloud.write(self.endpoint.did, changes)
        return Result("云端", changes)
