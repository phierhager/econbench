"""Bounded login throttling and salted password verification."""

import hashlib
import hmac
import ipaddress
import math
import secrets
import threading
import time
from collections import OrderedDict


ITERATIONS = 600_000


def password_hash(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest.hex()}"


def parse_hash(encoded):
    algorithm, rounds, salt, digest = encoded.split("$")
    if (
        algorithm != "pbkdf2_sha256"
        or rounds != str(ITERATIONS)
        or len(salt) != 32
        or len(digest) != 64
    ):
        raise ValueError("Invalid password hash")
    return bytes.fromhex(salt), bytes.fromhex(digest)


class PasswordVerifier:
    """Cache only keyed fingerprints of successful credentials, never passwords.

    Basic authentication accompanies every asset and polling request. The cache
    avoids running a slow password hash on every request. Including the stored
    hash in the fingerprint makes password changes revoke cached verification.
    """

    def __init__(self, clock=time.monotonic, ttl=300, capacity=256):
        self.clock, self.ttl, self.capacity = clock, ttl, capacity
        self.secret = secrets.token_bytes(32)
        self.cache = OrderedDict()
        self.lock = threading.Lock()

    def fingerprint(self, password, encoded):
        return hmac.digest(self.secret, encoded.encode() + b"\0" + password.encode(), "sha256")

    def cached(self, password, encoded):
        token = self.fingerprint(password, encoded)
        with self.lock:
            return self.cache.get(token, 0) > self.clock()

    def verify(self, password, encoded):
        salt, expected = parse_hash(encoded)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
        valid = hmac.compare_digest(digest, expected)
        if valid:
            self.remember(password, encoded)
        return valid

    def remember(self, password, encoded):
        with self.lock:
            token = self.fingerprint(password, encoded)
            self.cache[token] = self.clock() + self.ttl
            self.cache.move_to_end(token)
            while len(self.cache) > self.capacity:
                self.cache.popitem(last=False)


class LoginLimiter:
    """Reserve attempts before hashing; bound memory and group IPv6 by /64.

    Use only the ASGI client established by the trusted proxy middleware, never
    accept a browser's forwarded headers here. Verified cached logins bypass
    this limiter so a scanner on a shared network cannot disrupt active users.
    """

    def __init__(self, limit=10, window=60, capacity=4096, clock=time.monotonic):
        self.limit, self.window, self.capacity = limit, window, capacity
        self.clock = clock
        self.buckets = OrderedDict()
        self.lock = threading.Lock()

    def consume(self, host):
        try:
            address = ipaddress.ip_address(host)
            host = str(ipaddress.ip_network(f"{address}/64", strict=False)) if address.version == 6 else str(address)
        except ValueError:
            pass
        now = self.clock()
        with self.lock:
            started, attempts = self.buckets.get(host, (now, 0))
            if now - started >= self.window:
                started, attempts = now, 0
            if attempts >= self.limit:
                return max(1, math.ceil(self.window - (now - started)))
            self.buckets[host] = (started, attempts + 1)
            self.buckets.move_to_end(host)
            while len(self.buckets) > self.capacity:
                self.buckets.popitem(last=False)
        return 0
