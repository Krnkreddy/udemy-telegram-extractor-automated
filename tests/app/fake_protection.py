"""Takes the place of DPAPI on systems without it. It is not secure, and only the tests use it."""

import hashlib
from dataclasses import dataclass

from udemy_app.errors import SessionUnreadable


@dataclass
class FakeProtection:
    user: str = "first user"

    def _stream(self, data):
        key = b"".join(hashlib.sha256(f"{self.user}{n}".encode()).digest() for n in range(len(data) // 32 + 1))
        return bytes(a ^ b for a, b in zip(data, key, strict=False))

    def _seal(self, data):
        return hashlib.sha256(self.user.encode() + data).digest()

    def encrypt(self, data):
        return self._seal(data) + self._stream(data)

    def decrypt(self, data):
        plain = self._stream(data[32:])
        if self._seal(plain) != data[:32]:
            raise SessionUnreadable("damaged, or another user")
        return plain
