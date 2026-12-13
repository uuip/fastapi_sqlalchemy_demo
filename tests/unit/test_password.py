import threading

from app.core.password import (
    hash_password,
    hash_password_sync,
    password_hash,
    verify_password,
    verify_password_sync,
)


def test_hash_password_sync_returns_verifiable_hash():
    hashed = hash_password_sync("mypassword")
    assert isinstance(hashed, str)
    assert hashed != "mypassword"
    assert verify_password_sync("mypassword", hashed) is True
    assert verify_password_sync("wrong-password", hashed) is False


def test_different_passwords_produce_different_hashes():
    h1 = hash_password_sync("password-a")
    h2 = hash_password_sync("password-b")
    assert h1 != h2


async def test_async_password_helpers_run_off_event_loop(monkeypatch):
    main_thread = threading.get_ident()
    hash_threads = []
    verify_threads = []
    real_hash = password_hash.hash
    real_verify = password_hash.verify

    def track_hash(value):
        hash_threads.append(threading.get_ident())
        return real_hash(value)

    def track_verify(plain, hashed):
        verify_threads.append(threading.get_ident())
        return real_verify(plain, hashed)

    monkeypatch.setattr(password_hash, "hash", track_hash)
    monkeypatch.setattr(password_hash, "verify", track_verify)

    hashed = await hash_password("secret-pw")
    assert await verify_password("secret-pw", hashed) is True
    assert await verify_password("wrong-pw", hashed) is False
    assert hash_threads
    assert all(t != main_thread for t in hash_threads)
    assert len(verify_threads) == 2
    assert all(t != main_thread for t in verify_threads)
