"""MIoT transports for the main light of xiaomi.light.bar2."""

import hashlib
import json
import logging
import re
import sys
import time
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
from mijiaAPI import apis

MODEL = "xiaomi.light.bar2"
DEFAULT_NAME = "米家显示器挂灯2"
PROPERTIES = {"on_2": 1, "brightness": 2, "color_temperature": 3}
PRIVATE_NETWORKS = tuple(
    map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)

# These libraries can log decrypted responses, login URLs or handshake data.
for logger in (
    "mijiaAPI",
    "miio.miioprotocol",
    "miio.protocol",
    "urllib3.connectionpool",
):
    logging.getLogger(logger).disabled = True


class TimedSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", (2, 3))
        return super().request(method, url, **kwargs)


# mijiaAPI 5.0 also uses standalone GETs during credential refresh. Scope
# the defaults to that module, leaving requests and other clients untouched.
class _TimedRequests:
    Session = TimedSession
    exceptions = requests.exceptions

    @staticmethod
    def get(url, **kwargs):
        with TimedSession() as session:
            return session.get(url, **kwargs)


apis.requests = _TimedRequests


class Account(apis.mijiaAPI):
    def _save_auth_data(self):
        # Keep the library's file format, but publish only a complete 0600 file.
        path = self.auth_data_path
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.auth_data["saveTime"] = int(time.time() * 1000)
        with NamedTemporaryFile("w", dir=path.parent, delete_on_close=False) as tmp:
            json.dump(self.auth_data, tmp)
            tmp.flush()
            Path(tmp.name).replace(path)

    def QRlogin(self):
        # Only the explicit, interactive login may display a QR code.
        if not sys.stdout.isatty():
            raise RuntimeError("请在终端登录")
        data = self._get_qr_login_data()
        if data.get("refreshed"):
            return self.auth_data
        self._print_qr(data["loginUrl"])
        return self._complete_qr_login(data)


@dataclass(frozen=True)
class Endpoint:
    did: str = field(repr=False)
    ip: str = field(default="", repr=False)
    token: str = field(default="", repr=False)

    @property
    def usable(self):
        try:
            address = IPv4Address(self.ip)
        except ValueError:
            return False
        return (
            any(address in net for net in PRIVATE_NETWORKS)
            and isinstance(self.token, str)
            and bool(re.fullmatch(r"[0-9a-fA-F]{32}", self.token))
            and int(self.token, 16) != 0
        )


class Keychain:
    """Cache credentials only in Apple's login keychain, scoped by account and lamp."""

    service = "MiLight LAN"

    def __init__(self, user, name):
        self.key = hashlib.sha256(f"{user}\0{name}".encode()).hexdigest()
        self.store = None
        if user and sys.platform == "darwin":
            try:
                from keyring.backends.macOS import Keyring

                self.store = Keyring()
            except Exception:
                pass

    def load(self):
        if self.store:
            try:
                value = self.store.get_password(self.service, self.key)
                if value:
                    endpoint = Endpoint(**json.loads(value))
                    if endpoint.usable and endpoint.did.isdecimal():
                        return endpoint
            except Exception:
                self.store = None
        return None

    def save(self, endpoint):
        if self.store and endpoint.usable:
            try:
                self.store.set_password(
                    self.service, self.key, json.dumps(vars(endpoint))
                )
            except Exception:
                self.store = None


def validate(changes):
    limits = {"brightness": (1, 100), "color_temperature": (2700, 6500)}
    if not changes or not changes.keys() <= PROPERTIES.keys():
        raise ValueError("无效属性")
    for key, value in changes.items():
        if key == "on_2":
            if type(value) is not bool:
                raise ValueError("无效开关")
        else:
            lo, hi = limits[key]
            if type(value) is not int or not lo <= value <= hi:
                raise ValueError("属性超出范围")


def params(did, keys):
    return [dict(did=did, siid=2, piid=PROPERTIES[k]) for k in keys]


def write_params(did, changes):
    return [dict(p, value=changes[k]) for k, p in zip(changes, params(did, changes))]


def parse(rows, keys, *, writing=False):
    if not isinstance(rows, list) or len(rows) != len(keys):
        raise IOError("属性响应不完整")
    indexed = {(r["siid"], r["piid"]): r for r in rows}
    result = {}
    for key in keys:
        row = indexed[2, PROPERTIES[key]]
        if row["code"] not in ((0, 1) if writing else (0,)):
            raise IOError("设备未接受属性请求")
        if not writing:
            result[key] = row["value"]
    if not writing:
        validate(result)
    return result


class Cloud:
    def __init__(self, name):
        self.name = name
        self.api = Account()
        self.cache = Keychain(self.api.auth_data.get("userId"), name)

    def discover(self):
        if not self.api.auth_data:
            raise LoginRequired()
        matches = [
            d
            for d in self.api.get_devices_list()
            if d.get("name") == self.name and d.get("model") == MODEL
        ]
        if len(matches) != 1:
            raise LookupError("挂灯名称不唯一或未找到")
        d = matches[0]
        return Endpoint(str(d["did"]), d.get("localip") or "", d.get("token") or "")

    def read(self, did):
        # get_devices_prop hardcodes datasource=1, which returned stale pre-LAN values.
        rows = self.api._request(
            "/miotspec/prop/get", {"params": params(did, PROPERTIES), "datasource": 2}
        )
        return parse(rows, PROPERTIES)

    def write(self, did, changes):
        rows = write_params(did, changes)
        parse(self.api.set_devices_prop(rows), changes, writing=True)


class LoginRequired(Exception):
    pass


def connect(endpoint):
    # Import in the worker only. Cloud control still works without python-miio.
    from miio.miioprotocol import MiIOProtocol

    class LampProtocol(MiIOProtocol):
        def send_handshake(self, *, retry_count=0):
            # In 0.5.12 the default discovery ignores the socket timeout.
            message = self.discover(self.ip, timeout=self._timeout)
            if message is None:
                raise TimeoutError()
            header = message.header.value
            if int.from_bytes(header.device_id, "big") != int(endpoint.did):
                raise IOError("设备不匹配")
            self._device_id = header.device_id
            self._device_ts = header.ts
            self._discovered = True
            return message

    return LampProtocol(endpoint.ip, endpoint.token, timeout=0.65)


class Lan:
    def __init__(self, endpoint):
        self.did = endpoint.did
        self.protocol = connect(endpoint)

    def read(self):
        rows = self.protocol.send(
            "get_properties", params(self.did, PROPERTIES), retry_count=0
        )
        return parse(rows, PROPERTIES)

    def write(self, changes):
        rows = write_params(self.did, changes)
        reply = self.protocol.send("set_properties", rows, retry_count=0)
        parse(reply, changes, writing=True)
