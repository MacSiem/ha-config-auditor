"""Instance-scoped, in-memory state of a completed server audit."""

import asyncio
from copy import deepcopy
from datetime import datetime


class AuditState:
    """Keep no report details and notify entities only after a valid audit."""

    def __init__(self):
        self.active = True
        self.snapshot = None
        self._listeners = set()
        self.lock = asyncio.Lock()
        self._report = None
        self._instance = None

    def cache_report(self, report, instance):
        self._instance = instance
        self._report = deepcopy(report) if self.active and instance else None

    def cached_report(self, instance):
        if not self.active or not instance or instance != self._instance:
            self._report = self._instance = None
            return None
        return deepcopy(self._report)

    def subscribe(self, listener):
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def publish(self, report):
        if not self.active:
            return False
        try:
            timestamp = datetime.fromisoformat(report["generated_at"].replace("Z", "+00:00"))
            findings = report["findings"]
            if timestamp.utcoffset() is None or not isinstance(findings, list):
                return False
            counts = {status: 0 for status in ("fail", "warning", "skipped", "pass", "info")}
            for finding in findings:
                counts[finding["status"]] += 1
        except (KeyError, TypeError, ValueError, AttributeError):
            return False
        self.snapshot = {"last_audit": timestamp, **counts}
        for listener in tuple(self._listeners):
            listener()
        return True
