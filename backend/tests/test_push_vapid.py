"""Offline checks: VAPID object built from the .env PEM, cached, and accepted by pywebpush."""
import asyncio
import base64
import os
import sys
import unittest
from unittest.mock import AsyncMock, Mock, patch

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding, NoEncryption, PrivateFormat, PublicFormat,
)
from py_vapid import Vapid02

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import push  # noqa: E402


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def subscription(n):
    pub = ec.generate_private_key(ec.SECP256R1()).public_key()
    point = pub.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return {"endpoint": f"https://push.invalid/{n}", "keys": {"p256dh": b64(point), "auth": b64(os.urandom(16))}}


def dispatch(subs):
    """Run _dispatch with FCM and the HTTP layer mocked."""
    fcm = AsyncMock(return_value={"sent": 1, "total": 1})
    post = Mock(return_value=Mock(status_code=201))
    with patch.object(push.fcm_mod, "send_to_all", fcm), patch("pywebpush.requests.post", post):
        result = asyncio.run(push._dispatch(None, subs, None, "t", "b", "/", "tag"))
    fcm.assert_awaited_once()
    return result, post


class TestVapid(unittest.TestCase):
    def setUp(self):
        push._vapid.cache_clear()
        self.addCleanup(push._vapid.cache_clear)
        self.key = ec.generate_private_key(ec.SECP256R1())
        pem = self.key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
        self.env = {"VAPID_PRIVATE_KEY_PEM": pem.replace("\n", "\\n")}

    def test_built_from_escaped_pem_and_cached(self):
        with patch.dict(os.environ, self.env):
            vapid = push._vapid()
            self.assertIsInstance(vapid, Vapid02)
            self.assertEqual(vapid.public_key.public_numbers(), self.key.public_key().public_numbers())
            self.assertIs(push._vapid(), vapid)

    def test_real_webpush_accepts_the_object(self):
        with patch.dict(os.environ, self.env):
            result, post = dispatch([subscription(1), subscription(2)])
        self.assertEqual(post.call_count, 2)
        self.assertEqual((result["sent"], result["errors"], result["total"]), (3, 0, 3))

    def test_bad_key_logged_once_and_fcm_continues(self):
        with patch.dict(os.environ, {"VAPID_PRIVATE_KEY_PEM": "invalid"}), \
             self.assertLogs(push.logger, "WARNING") as logs:
            for _ in range(2):
                result, post = dispatch([subscription(1), subscription(2)])
                post.assert_not_called()
                self.assertEqual((result["sent"], result["errors"]), (1, 2))
        self.assertEqual(len(logs.records), 1)


if __name__ == "__main__":
    unittest.main()
