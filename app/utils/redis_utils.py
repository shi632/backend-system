import datetime
import json

from app.database.redis_client import redis_client


def _json_serializer(obj):
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    raise TypeError(f"Object of type {obj.__class__.__name__} is not JSON serializable")


async def cache_get(key):
    redis_conn = await redis_client.get()  # Await the async get()
    value = await redis_conn.get(key)
    if value:
        return json.loads(value)
    return None


async def cache_set(key, value, ttl=300):
    redis_conn = await redis_client.get()
    await redis_conn.setex(key, ttl, json.dumps(value, default=_json_serializer))


async def invalidate_cache_by_pattern(pattern: str):
    redis_conn = await redis_client.get()
    keys = await redis_conn.keys(pattern)
    if keys:
        await redis_conn.delete(*keys)


# ---------------------------------------------------------------------------
# Salary OTP / grant helpers (ephemeral state for the salary view flow)
# ---------------------------------------------------------------------------

# Redis key shapes — single source of truth so we can revoke / inspect cleanly.
_SALARY_OTP_KEY = "salary_otp:{user_id}"
_SALARY_OTP_RATE_KEY = "salary_otp_rate:{user_id}"
_SALARY_LOCKOUT_KEY = "salary_lockout:{user_id}"
_SALARY_GRANT_KEY = "salary_grant:{user_id}"

# How long an OTP code is valid after being generated.
# When the user hits `request-otp`, an OTP is created and stored in Redis under
# `salary_otp:{user_id}`. After this TTL, Redis auto-deletes it and verification
# returns "OTP expired or not requested. Please request a new one."
_OTP_TTL_SECONDS = 300            # 5 min for OTP entry

# The time window during which OTP requests are counted toward the rate limit.
# Works like a sliding bucket: the first OTP request starts the timer; every
# subsequent `request-otp` within the window increments the counter. After the
# window elapses with no requests, the counter resets.
_OTP_RATE_WINDOW = 900           # 15 min sliding window

# Maximum OTP requests a user can make inside `_OTP_RATE_WINDOW`.
# The (N+1)th request is blocked with a "too many requests" error. Prevents OTP
# spam, SMS/email bombing, and cost abuse.
_OTP_RATE_MAX = 3                 # 3 OTP requests per 15 min per user

# Maximum wrong OTP entries allowed for a single OTP code.
# Each wrong attempt increments `attempts` on the OTP record. On the final wrong
# attempt the OTP is deleted and the user is locked out (see `_LOCKOUT_TTL_SECONDS`).
# Stops brute-forcing the 6-digit code.
_OTP_MAX_ATTEMPTS = 3             # at most 3 wrong attempts per OTP

# How long a user is fully locked out after exceeding `_OTP_MAX_ATTEMPTS`.
# Stored under `salary_lockout:{user_id}`. During lockout the user cannot
# request or verify any OTP — they receive a 429 with remaining seconds.
_LOCKOUT_TTL_SECONDS = 1800       # 30 min lockout after too many failures

# How long the user can view plaintext salary data after a successful OTP verify.
# On success a `salary_grant:{user_id}` key is written with this TTL. Salary
# endpoints check this grant: if absent → masked data; if present → plaintext.
# After it expires the user must re-verify with a new OTP.
_GRANT_TTL_SECONDS = 600          # 10 min plaintext-view grant


async def _redis():
    return await redis_client.get()


async def get_salary_lockout(user_id: int) -> int:
    """Return remaining lockout seconds (0 if not locked out)."""
    conn = await _redis()
    key = _SALARY_LOCKOUT_KEY.format(user_id=user_id)
    if await conn.exists(key):
        ttl = await conn.ttl(key)
        return max(ttl, 0)
    return 0


async def set_salary_lockout(user_id: int) -> None:
    conn = await _redis()
    key = _SALARY_LOCKOUT_KEY.format(user_id=user_id)
    await conn.setex(key, _LOCKOUT_TTL_SECONDS, "1")


async def get_salary_otp_rate(user_id: int) -> int:
    """Return current OTP-request count in the active window."""
    conn = await _redis()
    val = await conn.get(_SALARY_OTP_RATE_KEY.format(user_id=user_id))
    try:
        return int(val) if val is not None else 0
    except (TypeError, ValueError):
        return 0


async def incr_salary_otp_rate(user_id: int) -> int:
    """Atomically increment the OTP-request counter; set TTL on first hit."""
    conn = await _redis()
    key = _SALARY_OTP_RATE_KEY.format(user_id=user_id)
    count = await conn.incr(key)
    if count == 1:
        await conn.expire(key, _OTP_RATE_WINDOW)
    return count


async def get_existing_salary_otp(user_id: int) -> dict | None:
    """Return the in-flight OTP record (if any), including remaining TTL."""
    conn = await _redis()
    key = _SALARY_OTP_KEY.format(user_id=user_id)
    raw = await conn.get(key)
    if not raw:
        return None
    record = json.loads(raw)
    record["ttl"] = max(await conn.ttl(key), 0)
    return record


async def set_salary_otp(user_id: int, otp_hash: str, scope: str, request_id: str) -> None:
    conn = await _redis()
    payload = {
        "hash": otp_hash,
        "scope": scope,
        "attempts": 0,
        "request_id": request_id,
    }
    await conn.setex(
        _SALARY_OTP_KEY.format(user_id=user_id),
        _OTP_TTL_SECONDS,
        json.dumps(payload),
    )


async def consume_salary_otp_attempt(user_id: int) -> int | None:
    """
    Increment attempt count on the active OTP record.
    Returns new attempt count, or None if the OTP no longer exists.
    """
    conn = await _redis()
    key = _SALARY_OTP_KEY.format(user_id=user_id)
    raw = await conn.get(key)
    if not raw:
        return None
    record = json.loads(raw)
    record["attempts"] = int(record.get("attempts", 0)) + 1
    ttl = max(await conn.ttl(key), 1)
    await conn.setex(key, ttl, json.dumps(record))
    return record["attempts"]


async def delete_salary_otp(user_id: int) -> None:
    conn = await _redis()
    await conn.delete(_SALARY_OTP_KEY.format(user_id=user_id))


async def set_salary_grant(user_id: int, scope: str, request_id: str) -> dict:
    """Record an active 'plaintext salary view' grant for `user_id`."""
    conn = await _redis()
    granted_at = datetime.datetime.utcnow().isoformat()
    payload = {
        "scope": scope,
        "request_id": request_id,
        "granted_at": granted_at,
        "ttl": _GRANT_TTL_SECONDS,
    }
    await conn.setex(
        _SALARY_GRANT_KEY.format(user_id=user_id),
        _GRANT_TTL_SECONDS,
        json.dumps(payload),
    )
    return payload


async def get_salary_grant(user_id: int) -> dict | None:
    """Return the active grant + remaining TTL, or None."""
    conn = await _redis()
    key = _SALARY_GRANT_KEY.format(user_id=user_id)
    raw = await conn.get(key)
    if not raw:
        return None
    record = json.loads(raw)
    record["ttl"] = max(await conn.ttl(key), 0)
    return record


async def revoke_salary_grant(user_id: int) -> None:
    conn = await _redis()
    await conn.delete(_SALARY_GRANT_KEY.format(user_id=user_id))


# Constants exported so callers/UI can quote consistent limits / messages.
SALARY_OTP_TTL_SECONDS = _OTP_TTL_SECONDS
SALARY_OTP_RATE_MAX = _OTP_RATE_MAX
SALARY_OTP_RATE_WINDOW = _OTP_RATE_WINDOW
SALARY_OTP_MAX_ATTEMPTS = _OTP_MAX_ATTEMPTS
SALARY_GRANT_TTL_SECONDS = _GRANT_TTL_SECONDS
SALARY_LOCKOUT_TTL_SECONDS = _LOCKOUT_TTL_SECONDS
