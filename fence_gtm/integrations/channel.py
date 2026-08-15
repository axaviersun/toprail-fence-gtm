"""Simulated outbound channels.

Per the challenge safety rules the agent never contacts real people or spends
real money - sends are recorded here as simulated events. Swapping in a real
provider (Twilio/SendGrid/etc.) is a drop-in change to this class.
"""
from __future__ import annotations

import time
from typing import Dict, List, Any


class SimulatedChannels:
    def __init__(self) -> None:
        self.sent: List[Dict[str, Any]] = []

    def send(self, channel: str, to: str, message: str) -> Dict[str, Any]:
        rec = {
            "ts": time.time(),
            "channel": channel,
            "to": to,
            "message": message,
            "simulated": True,
        }
        self.sent.append(rec)
        return rec

    def last(self) -> Dict[str, Any]:
        return self.sent[-1] if self.sent else {}
