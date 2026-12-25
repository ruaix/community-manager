import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Callable, Iterable

from fastapi import Depends, HTTPException, Request, status

DATA_DIR = Path(os.environ.get("COMMUNITY_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

ROLE_LABELS = {
    "admin": "超级管理员",
    "manager": "物业管家",
    "finance": "财务专员",
    "viewer": "只读访客",
}


def _get_secret_key() -> bytes:
    env_secret = os.environ.get("COMMUNITY_SECRET_KEY")
    if env_secret:
        return env_secret.encode("utf-8")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    secret_file = DATA_DIR / ".secret_key"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip().encode("utf-8")
    key = secrets.token_hex(32)
    secret_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return key.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256$120000${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters_s, salt, digest_hex = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s))
        return hmac.compare_digest(dk.hex(), digest_hex)
    except Exception:
        return False


def validate_password_strength(password: str) -> None:
    """Enforces >= 8 chars with uppercase, lowercase, digit, and special character."""
    if not password or len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="密码至少需要 8 位，且须包含大写字母、小写字母、数字和特殊字符",
        )
    has_upper = any("A" <= ch <= "Z" for ch in password)
    has_lower = any("a" <= ch <= "z" for ch in password)
    has_digit = any("0" <= ch <= "9" for ch in password)
    has_special = any(not ch.isalnum() and not ch.isspace() for ch in password)
    if not (has_upper and has_lower and has_digit and has_special):
        missing = []
        if not has_upper:
            missing.append("大写字母")
        if not has_lower:
            missing.append("小写字母")
        if not has_digit:
            missing.append("数字")
        if not has_special:
            missing.append("特殊字符")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"密码强度不足：缺少{'、'.join(missing)}（需至少 8 位且包含大小写字母、数字和特殊字符）",
        )


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def create_access_token(user_id: int, username: str, role: str, display_name: str) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload_dict = {
        "sub": user_id,
        "username": username,
        "role": role,
        "display_name": display_name,
        "iat": int(time.time()),
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    payload = _b64url_encode(json.dumps(payload_dict, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(_get_secret_key(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("malformed token")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = hmac.new(_get_secret_key(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected_sig, _b64url_decode(sig_b64)):
            raise ValueError("invalid signature")
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if payload.get("exp", 0) < time.time():
            raise ValueError("token expired")
        return payload
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效或未授权，请重新登录",
        ) from exc


def extract_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    query_token = request.query_params.get("token")
    if query_token:
        return query_token.strip()
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录系统")


def get_current_user(request: Request) -> dict:
    from backend.database import get_conn

    token = extract_token(request)
    payload = decode_access_token(token)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, display_name, role, active FROM users WHERE id = ?",
            (payload["sub"],),
        ).fetchone()
    if not row or not row["active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已停用")
    return dict(row)


def require_roles(*allowed_roles: str) -> Callable:
    allowed: Iterable[str] = set(allowed_roles)

    def _checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"当前角色（{ROLE_LABELS.get(user['role'], user['role'])}）无权执行此操作",
            )
        return user

    return _checker


ENC_PREFIX = "enc:v1:"


def _derive_pii_keys() -> tuple[bytes, bytes]:
    master = _get_secret_key()
    enc_key = hmac.new(master, b"pii-enc-key-v1", hashlib.sha256).digest()
    mac_key = hmac.new(master, b"pii-mac-key-v1", hashlib.sha256).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_pii(plain: str | None) -> str:
    """Encrypts a sensitive string (phone/id_card) for storage; preserves empty values."""
    if not plain:
        return ""
    s = str(plain).strip()
    if not s or s.startswith(ENC_PREFIX):
        return s
    enc_key, mac_key = _derive_pii_keys()
    nonce = secrets.token_bytes(16)
    raw = s.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(raw))
    ct = bytes(a ^ b for a, b in zip(raw, ks))
    tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()[:16]
    return ENC_PREFIX + _b64url_encode(nonce + tag + ct)


def decrypt_pii(stored: str | None) -> str:
    """Decrypts an enc:v1 value; transparently returns legacy unencrypted values for backward compatibility."""
    if not stored:
        return ""
    s = str(stored).strip()
    if not s.startswith(ENC_PREFIX):
        return s
    try:
        blob = _b64url_decode(s[len(ENC_PREFIX) :])
        if len(blob) < 32:
            return ""
        nonce, tag, ct = blob[:16], blob[16:32], blob[32:]
        enc_key, mac_key = _derive_pii_keys()
        expected_tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected_tag):
            return ""
        ks = _keystream(enc_key, nonce, len(ct))
        raw = bytes(a ^ b for a, b in zip(ct, ks))
        return raw.decode("utf-8")
    except Exception:
        return ""


def mask_phone(phone: str | None) -> str:
    s = decrypt_pii(phone)
    if not s:
        return ""
    if len(s) >= 7:
        return f"{s[:3]}****{s[-4:]}"
    if len(s) >= 4:
        return f"{s[:2]}****"
    return "****"


def mask_id_card(id_card: str | None) -> str:
    s = decrypt_pii(id_card)
    if not s:
        return ""
    if len(s) >= 10:
        return f"{s[:4]}{'*' * (len(s) - 8)}{s[-4:]}"
    if len(s) >= 6:
        return f"{s[:2]}****{s[-2:]}"
    return "****"
