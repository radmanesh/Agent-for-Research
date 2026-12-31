"""Proof that a loopback peer holds the pairing token, without revealing it.

endpoint.json can outlive the backend, so the recorded port may belong to
another local process. Clients therefore challenge the peer before they send
the bearer token: the peer must return an HMAC over a fresh client nonce and
the port the client dialed. The port binds the answer to the listening socket,
so a process on a stale port cannot relay the challenge to a backend that has
restarted on a different port.
"""

import hashlib
import hmac
import re
import secrets

PROOF_PATH = "/v1/proof"
# Domain separation: this key is never used to authenticate any other message.
PROOF_CONTEXT = "zotero-research-agent/backend-proof/v1"
NONCE = re.compile(r"[0-9a-f]{64}")


def new_nonce() -> str:
    return secrets.token_hex(32)


def backend_proof(token: str, port: int, nonce: str) -> str:
    if type(port) is not int or not NONCE.fullmatch(nonce):
        raise ValueError("invalid_proof_challenge")
    message = f"{PROOF_CONTEXT}\n{port}\n{nonce}"
    return hmac.new(
        token.encode("utf-8"), message.encode("ascii"), hashlib.sha256
    ).hexdigest()


def proves_backend(response, token: str, port: int, nonce: str) -> bool:
    """True only for a 200 JSON answer carrying the expected proof."""
    try:
        if response.status_code != 200:
            return False
        value = response.json()
        proof = value.get("proof") if isinstance(value, dict) else None
        return isinstance(proof, str) and hmac.compare_digest(
            proof.encode("utf-8"), backend_proof(token, port, nonce).encode("ascii")
        )
    except (ValueError, TypeError, AttributeError):
        return False
