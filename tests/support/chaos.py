"""Random fault injection for the demo data set.

Only tests marked ``flaky`` or ``unstable`` should roll chaos. Every attempt rolls again,
so reruns usually recover ``flaky`` tests while ``unstable`` tests fail outright.
``CHAOS=off`` disables injection; ``CHAOS_RATE`` scales every probability.

Injected faults are queued here and attached by ``tests/conftest.py`` to the report of
the phase they happened in as a ``("chaos", "<fault> (p=0.25)")`` user property, so
rolls made inside class- or module-scoped fixtures are recorded too.
"""

from __future__ import annotations

import os
import random


class Chaos:
    def __init__(self, enabled: bool, rate: float) -> None:
        self.enabled = enabled
        self.rate = rate
        self._injected: list[str] = []

    @classmethod
    def from_env(cls) -> Chaos:
        return cls(
            enabled=os.environ.get("CHAOS", "on").lower() != "off",
            rate=float(os.environ.get("CHAOS_RATE", "1")),
        )

    def roll(self, fault: str, probability: float) -> bool:
        if not self.enabled:
            return False
        p = min(1.0, max(0.0, probability * self.rate))
        hit = random.random() < p
        if hit:
            self._injected.append(f"{fault} (p={p:.2f})")
        return hit

    def fault_headers(self, fault: str, probability: float) -> dict[str, str]:
        """Headers that make the Acme API answer 503 when the roll hits."""
        return {"x-simulate-fault": "1"} if self.roll(fault, probability) else {}

    def latency_headers(self, fault: str, probability: float, ms: int) -> dict[str, str]:
        """Headers that make the Acme API answer ``ms`` milliseconds late when the roll hits."""
        return {"x-simulate-latency": str(ms)} if self.roll(fault, probability) else {}

    def drain(self) -> list[str]:
        injected, self._injected = self._injected, []
        return injected


chaos = Chaos.from_env()
