import time

_pending = {}


def request_banner_upload(guild_id: int, user_id: int):
    _pending[(guild_id, user_id)] = time.monotonic() + 300


def upload_is_pending(guild_id: int, user_id: int) -> bool:
    key = (guild_id, user_id)
    deadline = _pending.get(key)
    if deadline is None:
        return False
    if time.monotonic() > deadline:
        _pending.pop(key, None)
        return False
    return True


def consume_banner_upload(guild_id: int, user_id: int):
    _pending.pop((guild_id, user_id), None)
