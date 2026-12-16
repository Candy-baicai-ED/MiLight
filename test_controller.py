"""Offline tests. No account, Keychain or hardware access."""

import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import requests

from controller import Controller
from transport import (
    Account,
    Cloud,
    Endpoint,
    Lan,
    TimedSession,
    PROPERTIES,
    parse,
    params,
)


STATE = {"on_2": True, "brightness": 60, "color_temperature": 4000}


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.cloud = Mock()
        self.endpoint = Endpoint("123", "192.168.1.3", "ab" * 16)
        self.cloud.cache.load.return_value = self.endpoint
        self.cloud.discover.return_value = self.endpoint
        self.cloud.read.return_value = STATE.copy()
        self.lan = Mock()
        self.lan.read.return_value = STATE.copy()
        self.factory = Mock(return_value=self.lan)
        self.c = Controller(
            "test", clock=lambda: self.now, cloud=self.cloud, lan_factory=self.factory
        )

    def test_cached_start_and_scene_without_cloud(self):
        self.assertEqual(self.c.read().channel, "局域网")
        self.assertEqual(self.c.apply(STATE).channel, "局域网")
        self.lan.write.assert_called_once_with(STATE)
        self.cloud.discover.assert_not_called()
        self.cloud.read.assert_not_called()
        self.cloud.write.assert_not_called()
        self.assertNotIn(self.endpoint.token, repr(self.endpoint))

    def test_timeout_cooldown_and_read_only_recovery(self):
        self.lan.read.side_effect = [TimeoutError(), STATE]
        self.assertEqual(self.c.read().channel, "云端")
        self.now = 7
        self.c.read()
        self.assertEqual(self.lan.read.call_count, 1)
        self.c.apply({"on_2": False})
        self.cloud.write.assert_called_once_with("123", {"on_2": False})
        self.now = 8
        self.assertEqual(self.c.read().channel, "局域网")
        self.lan.write.assert_not_called()
        self.cloud.discover.assert_not_called()

    def test_lost_reply_and_partial_write(self):
        self.c.read()
        self.lan.write.side_effect = TimeoutError()
        self.c.apply(dict(STATE, brightness=80))
        self.cloud.write.assert_called_once_with("123", {"brightness": 80})

    def test_no_duplicate_after_lost_reply(self):
        self.c.read()
        self.lan.write.side_effect = TimeoutError()
        self.assertEqual(self.c.apply(STATE).channel, "云端")
        self.cloud.write.assert_not_called()

    def test_both_down_then_recover(self):
        self.lan.read.side_effect = [TimeoutError(), STATE]
        self.cloud.read.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.c.read()
        self.now = 9
        self.assertEqual(self.c.read().channel, "局域网")

    def test_refresh_credentials(self):
        new = Endpoint("123", "192.168.1.8", "cd" * 16)
        self.cloud.discover.return_value = new
        self.lan.read.side_effect = [TimeoutError(), TimeoutError(), STATE]
        self.c.read()
        self.now = 8
        self.assertEqual(self.c.read().channel, "局域网")
        self.factory.assert_called_with(new)
        self.cloud.cache.save.assert_called_once_with(new)

    def test_bad_token_and_different_device(self):
        self.cloud.cache.load.return_value = None
        self.cloud.discover.side_effect = [
            Endpoint("123"),
            Endpoint("456", "192.168.1.5", "ab" * 16),
        ]
        self.assertEqual(self.c.read().channel, "云端")
        self.now = 9
        self.assertEqual(self.c.read().channel, "云端")
        self.factory.assert_not_called()
        self.cloud.read.assert_called_with("123")

    def test_reject_invalid_before_io(self):
        for invalid in (
            {"on_2": 1},
            {"color_temperature": 2600},
            {"brightness": 101},
            {"other": True},
            {},
        ):
            with self.assertRaises(ValueError):
                self.c.apply(invalid)
        self.factory.assert_not_called()
        self.cloud.cache.load.assert_not_called()


class ProtocolTests(unittest.TestCase):
    def test_private_auth_file(self):
        with TemporaryDirectory() as directory:
            account = Account(directory)
            account._save_auth_data()
            account._save_auth_data()
            self.assertEqual(account.auth_data_path.stat().st_mode & 0o777, 0o600)

    def test_out_of_order_and_partial_errors(self):
        rows = [
            dict(row, code=0, value=value)
            for row, value in zip(params("123", STATE), STATE.values())
        ]
        self.assertEqual(parse(rows[::-1], PROPERTIES), STATE)
        with self.assertRaises(IOError):
            parse(rows[:-1], PROPERTIES)
        rows[2]["code"] = -1
        with self.assertRaises(IOError):
            parse(rows, PROPERTIES, writing=True)

    def test_cloud_asks_for_live_values(self):
        cloud = Cloud.__new__(Cloud)
        cloud.api = Mock()
        cloud.api._request.return_value = [
            dict(row, code=0, value=value)
            for row, value in zip(params("123", STATE), STATE.values())
        ]
        self.assertEqual(cloud.read("123"), STATE)
        self.assertEqual(cloud.api._request.call_args.args[1]["datasource"], 2)

    def test_bounded_timeouts(self):
        with patch.object(requests.Session, "request") as request:
            TimedSession().post("https://example.invalid/")
            self.assertEqual(request.call_args.kwargs["timeout"], (2, 3))
        with patch(
            "miio.miioprotocol.MiIOProtocol.discover", return_value=None
        ) as discover:
            with self.assertRaises(TimeoutError):
                Lan(Endpoint("123", "192.168.1.3", "ab" * 16)).read()
            discover.assert_called_once_with("192.168.1.3", timeout=0.65)
