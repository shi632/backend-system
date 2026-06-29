"""
OTP generation, hashing, and verification helpers used by the salary view flow.

OTP value itself is short-lived (Redis TTL ~5 min) so we hash with SHA-256 +
pepper rather than bcrypt for low latency. Verification uses constant-time
comparison to mitigate timing attacks.
"""
import hashlib
import hmac
import os
import secrets


_OTP_PEPPER = os.getenv("SALARY_OTP_PEPPER", "")


def generate_otp(digits: int = 6) -> str:
    """Return a zero-padded numeric OTP using a CSPRNG."""
    upper = 10 ** digits
    return f"{secrets.randbelow(upper):0{digits}d}"


def hash_otp(otp: str) -> str:
    """SHA-256(otp || pepper) as hex. Pepper kept out of the DB / Redis."""
    return hashlib.sha256((otp + _OTP_PEPPER).encode("utf-8")).hexdigest()


def verify_otp(plain_otp: str, hashed_otp: str) -> bool:
    """Constant-time comparison of a candidate OTP against the stored hash."""
    if not plain_otp or not hashed_otp:
        return False
    candidate = hash_otp(plain_otp)
    return hmac.compare_digest(candidate, hashed_otp)
