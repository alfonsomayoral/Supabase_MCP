# clients/cost_confirmation.py
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass
class CostConfirmationStore:
    """
    In-memory store to support a two-step flow:
      - get_cost(...) returns cost + a cost_id token
      - confirm_cost(cost_id) marks it as confirmed for a short TTL
      - create_project/create_branch require confirmation (tool logic)

    This is intentionally simple and self-host friendly.
    For production / multi-instance, back it with Redis.
    """

    secret: str
    ttl_seconds: int = 30 * 60  # 30 min

    def __post_init__(self) -> None:
        self._confirmed: Dict[str, float] = {}  # token -> expires_at (unix)

    def _sign(self, payload_b64: str) -> str:
        mac = hmac.new(self.secret.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(mac).decode("utf-8").rstrip("=")

    def issue(self, payload: Dict[str, Any]) -> str:
        """
        Creates a signed token carrying the payload and issuance time.
        """
        now = int(time.time())
        body = {"iat": now, "payload": payload}
        raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(raw).decode("utf-8").rstrip("=")
        sig = self._sign(payload_b64)
        token = f"{payload_b64}.{sig}"
        return token

    def verify(self, token: str) -> Dict[str, Any] | None:
        """
        Verifies signature and basic expiry window (relative to iat).
        """
        try:
            payload_b64, sig = token.split(".", 1)
        except ValueError:
            return None
        expected = self._sign(payload_b64)
        if not hmac.compare_digest(expected, sig):
            return None
        # Decode
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("utf-8"))
        body = json.loads(raw.decode("utf-8"))
        if not isinstance(body, dict):
            return None
        iat = body.get("iat")
        if not isinstance(iat, int):
            return None
        if int(time.time()) - iat > self.ttl_seconds:
            return None
        payload = body.get("payload")
        if not isinstance(payload, dict):
            return None
        return payload

    def confirm(self, token: str) -> bool:
        """
        Marks the token as confirmed if valid.
        """
        payload = self.verify(token)
        if payload is None:
            return False
        self._confirmed[token] = time.time() + self.ttl_seconds
        return True

    def is_confirmed(self, token: str) -> bool:
        """
        True if confirmed and not expired.
        """
        exp = self._confirmed.get(token)
        if exp is None:
            return False
        if time.time() > exp:
            self._confirmed.pop(token, None)
            return False
        return True

    def cleanup(self) -> None:
        """
        Removes expired confirmations.
        """
        now = time.time()
        for t, exp in list(self._confirmed.items()):
            if now > exp:
                self._confirmed.pop(t, None)
