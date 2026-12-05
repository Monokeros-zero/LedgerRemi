import hmac
import os
import secrets
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .domain import Invalid, today
from .ledger import connect, initialize, migrate


# These identifiers are part of the authenticated file format.
VAULT_MAGIC = b'NoteMoney DB\x01'
EXPORT_MAGIC = b'NoteMoney ZIP\x01'


class Locked(Exception):
    pass


class Credentials(Exception):
    pass


class Backoff(Exception):
    pass


def derive(password, salt):
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode('utf-8'))


def seal(payload, key, salt, magic=VAULT_MAGIC):
    nonce = secrets.token_bytes(12)
    header = magic + salt + nonce
    return header + AESGCM(key).encrypt(nonce, payload, header)


def unseal(payload, key, magic=VAULT_MAGIC):
    offset = len(magic)
    if not payload.startswith(magic) or len(payload) < offset + 44:
        raise Invalid('加密文件格式无效')
    header = payload[:offset + 28]
    return AESGCM(key).decrypt(header[-12:], payload[len(header):], header)


def salt_from(payload):
    return payload[len(VAULT_MAGIC):len(VAULT_MAGIC) + 16]


def atomic_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='encrypted-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(payload)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        if os.name != 'nt':
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        Path(temporary).unlink(missing_ok=True)


class Vault:
    def __init__(self, directory, idle_seconds=1800):
        self.directory = Path(directory) if directory else None
        self.path = self.directory / 'ledger.nm' if self.directory else None
        self.idle_seconds = idle_seconds
        self.lock = threading.RLock()
        self.db = self.key = self.salt = self.token = self.payload = None
        self.timer = None
        self.deadline = self.retry_at = 0
        self.failures = 0
        self.version = 0
        self.import_previews = {}

    @property
    def configured(self):
        return self.path.is_file() if self.path else self.payload is not None

    def store(self, payload):
        if self.path:
            if self.configured and self.path.read_bytes() != self.payload:
                raise Invalid('数据文件已被另一进程修改，请重新启动服务')
            atomic_write(self.path, payload)
        self.payload = payload

    def setup(self, username, password):
        with self.lock:
            if self.configured:
                raise Invalid('账本已初始化')
            db = connect()
            try:
                initialize(db, username)
                salt = secrets.token_bytes(16)
                key = derive(password, salt)
                self.store(seal(db.serialize(), key, salt))
            except BaseException:
                db.close()
                raise
            return self.activate(db, key, salt)

    def login(self, username, password):
        with self.lock:
            now = time.monotonic()
            if now < self.retry_at:
                raise Backoff(max(1, int(self.retry_at - now + 0.999)))
            if not self.configured:
                raise Invalid('请先创建本地账本')
            payload = self.path.read_bytes() if self.path else self.payload
            local_salt = salt_from(payload)
            key = derive(password, local_salt)
            db = connect()
            try:
                db.deserialize(unseal(payload, key))
                owner = db.execute('SELECT username FROM owner WHERE id=1').fetchone()[0]
                if not hmac.compare_digest(username.encode('utf-8'), owner.encode('utf-8')):
                    raise InvalidTag
                self.payload = payload
                if migrate(db):
                    self.store(seal(db.serialize(), key, local_salt))
            except InvalidTag:
                db.close()
                self.failures += 1
                self.retry_at = time.monotonic() + min(60, 2 ** min(self.failures - 1, 6))
                raise Credentials from None
            except BaseException:
                db.close()
                raise
            self.failures = self.retry_at = 0
            return self.activate(db, key, local_salt)

    def activate(self, db, key, salt):
        self.close()
        self.db, self.key, self.salt = db, key, salt
        self.db.execute('PRAGMA foreign_keys=ON')
        try:
            self.snapshot()
        except BaseException:
            self.close()
            raise
        self.token = secrets.token_urlsafe(32)
        self.deadline = time.monotonic() + self.idle_seconds
        self.timer = threading.Timer(self.idle_seconds, self.expire, args=(self.token,))
        self.timer.daemon = True
        self.timer.start()
        return self.token

    def expire(self, token):
        with self.lock:
            if self.db is None or token != self.token:
                return
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                self.close()
                return
            self.timer = threading.Timer(remaining, self.expire, args=(token,))
            self.timer.daemon = True
            self.timer.start()

    def close(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            if self.db:
                self.db.close()
            self.db = self.key = self.salt = self.token = self.timer = None
            self.import_previews.clear()
            self.deadline = 0
            self.version += 1

    def authenticated(self, token, touch=True):
        if self.db and time.monotonic() >= self.deadline:
            self.close()
        if not self.token or not token or not token.isascii() or not hmac.compare_digest(self.token, token):
            raise Locked
        if touch:
            self.deadline = time.monotonic() + self.idle_seconds

    @contextmanager
    def write(self):
        previous = self.db.total_changes
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield self.db
            self.db.commit()
            if self.db.total_changes != previous:
                self.store(seal(self.db.serialize(), self.key, self.salt))
                self.version += 1
        except BaseException:
            if self.db.in_transaction:
                self.db.rollback()
            elif self.db.total_changes != previous:
                self.db.deserialize(unseal(self.payload, self.key))
                self.db.execute('PRAGMA foreign_keys=ON')
            raise

    def verify_password(self, password):
        if not hmac.compare_digest(derive(password, self.salt), self.key):
            raise Invalid('账本口令错误')

    def snapshot(self):
        if not self.directory:
            return
        folder = self.directory / 'snapshots'
        target = folder / f'{today().isoformat()}.nm'
        if not target.exists():
            atomic_write(target, self.payload)
        for path in sorted(folder.glob('????-??-??.nm'), reverse=True)[14:]:
            path.unlink()

    def snapshots(self):
        if not self.directory:
            return []
        return [path.stem for path in sorted((self.directory / 'snapshots').glob('????-??-??.nm'), reverse=True)]

    def restore(self, day, password):
        self.verify_password(password)
        if not self.directory or day not in self.snapshots():
            raise Invalid('未找到快照')
        payload = (self.directory / 'snapshots' / f'{day}.nm').read_bytes()
        db = connect()
        try:
            db.deserialize(unseal(payload, self.key))
            if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise Invalid('快照数据库校验失败')
            if migrate(db):
                payload = seal(db.serialize(), self.key, self.salt)
            atomic_write(self.directory / 'before-restore.nm', self.payload)
            self.store(payload)
        except (InvalidTag, sqlite3.DatabaseError) as exc:
            raise Invalid('快照无法解密或已损坏') from exc
        finally:
            db.close()
        self.close()
