# SPDX-License-Identifier: Apache-2.0
"""A call or a run's offer, before the daemon opens it: who signed it (ADR 0148 §13, `x-call-signature`;
ADR 0262 §4, `x-run-signature`).

Sealing hides a call from whoever is not its recipient. It does not say who sealed it: anyone who
knows the instance's public sealing key can seal to it, and that key crossed the organisation's
outbound proxy at enrolment. So a call is signed by the door, and an outpost makes only the calls
signed by a key its own policy file pins. From protocol 2 a run's offer is signed the same way, under
the same pinned keys, with a type and a first claim of its own so that neither passes for the other.

`signed_by` and `run_signed_by` are the whole check, in the contract's order, and they run before the
envelope is opened: the protected header is the contract's three members and its `kid` is one of the
pinned keys, compared as written; the signature verifies under that key; the claims are this call (this
offer), this instance and the digest of this envelope, and no other. Each answers the pinned key, or
`None`. A `None` is one refusal, `signature_refused`, which names the class and never the check that
failed.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Sequence

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from tranibor_contracts.outpost import (
    SIGNATURE_ALGORITHM,
    OutpostSealedCall,
    OutpostSealedRun,
    call_signature_claims,
    call_signature_header,
    run_signature_claims,
    run_signature_header,
)


def _verified(
    signature: str | None,
    *,
    pinned: Sequence[str],
    header_of: Callable[[str], dict[str, str]],
    expected: dict[str, str],
) -> str | None:
    """The pinned key that made this signature over exactly `expected`, or None."""
    if not isinstance(signature, str):
        return None
    try:
        header = jwt.get_unverified_header(signature)
    except jwt.InvalidTokenError:
        return None
    key = header.get("kid")
    # Nothing is verified under a key the policy file does not pin: the name is looked up first.
    if not isinstance(key, str) or key not in pinned or header != header_of(key):
        return None
    try:
        public = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(key + "=" * (-len(key) % 4)))
        claims = jwt.decode(signature, public, algorithms=[SIGNATURE_ALGORITHM])
    except (jwt.InvalidTokenError, ValueError):
        return None
    return key if claims == expected else None


def signed_by(handed: OutpostSealedCall, *, pinned: Sequence[str], instance_id: str) -> str | None:
    """The pinned key that signed this call for this instance, or None: the envelope stays closed."""
    return _verified(
        handed.signature,
        pinned=pinned,
        header_of=call_signature_header,
        expected=call_signature_claims(call_id=handed.id, instance_id=instance_id, sealed=handed.sealed),
    )


def run_signed_by(handed: OutpostSealedRun, *, pinned: Sequence[str], instance_id: str) -> str | None:
    """The pinned key that signed this offer for this instance, or None: the envelope stays closed, and
    nothing is started."""
    return _verified(
        handed.signature,
        pinned=pinned,
        header_of=run_signature_header,
        expected=run_signature_claims(run_id=handed.id, instance_id=instance_id, sealed=handed.sealed),
    )
