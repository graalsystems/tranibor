# SPDX-License-Identifier: Apache-2.0
"""What is asked before there is a session, under `/public/apps/{org}/{app}` (S112-23): `readPublicApp`,
`readAppManifest`, `readAppIcon`, `joinApp`, `askAppSignInCode`, `signInToApp`.

No route here depends on a sign-in, and nothing that includes this router may add one.
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
