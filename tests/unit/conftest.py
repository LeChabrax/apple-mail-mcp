"""Shared fixtures for unit tests."""

import subprocess
from typing import Any

import pytest

from apple_mail_mcp.mail_connector import AppleMailConnector
from apple_mail_mcp.security import rate_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    """Reset rate limiter state between tests to prevent cross-contamination."""
    rate_limiter.reset()


@pytest.fixture(autouse=True)
def _no_mail_launch(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Les tests mockent subprocess.run et comptent ses appels : le lancement
    masque de Mail en ajouterait. Les tests du lancement s'en dispensent par
    le marqueur ``real_mail_launch``."""
    if request.node.get_closest_marker("real_mail_launch"):
        return
    monkeypatch.setattr(
        "apple_mail_mcp.mail_connector._ensure_mail_running_hidden",
        lambda: None,
    )


@pytest.fixture(autouse=True)
def _no_applescript_keychain_fallback(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the unit suite off real AppleScript.

    On a Keychain miss, ``_get_imap_password_with_fallback`` calls
    ``_alternative_account_identifier`` → ``list_accounts()`` → real
    ``osascript`` (the #243 name↔UUID fallback). The ~14 keychain-miss
    unit tests mock ``get_imap_password``/``_resolve_imap_config`` but not
    that fallback, so each fired a live osascript call — ~0.85s locally but
    ~30s in CI (Mail.app unresponsive), ballooning the suite to ~5 min
    (#298). Stub it to ``None`` so the fallback re-raises the original
    ``MailKeychainEntryNotFoundError`` (what those tests already assert)
    without touching AppleScript.

    Tests that exercise the real fallback (``TestKeychainDualFormLookup``)
    mock ``list_accounts`` on the instance and opt out via the
    ``real_account_fallback`` marker.
    """
    if request.node.get_closest_marker("real_account_fallback"):
        return
    monkeypatch.setattr(
        AppleMailConnector,
        "_alternative_account_identifier",
        lambda self, account: None,
    )


@pytest.fixture(autouse=True)
def _no_real_osascript(monkeypatch: pytest.MonkeyPatch) -> None:
    """Aucun vrai ``osascript`` dans la suite unitaire.

    Un appel AppleScript non mocke (``resolve_inbox_name`` derriere une
    recherche, synchronisation des brouillons, dialogue de mot de passe)
    attend 30 s sur le runner macOS, ou Mail ne repond pas : sept appels
    suffisent a depasser le plafond de 5 min du job. Le binaire absent est
    ce que voit deja un poste Linux, ou ces tests passent. Un test qui
    mocke ``subprocess.run`` lui-meme remplace ce garde.
    """
    real_run = subprocess.run

    def guarded_run(*args: Any, **kwargs: Any) -> Any:
        cmd = args[0] if args else kwargs.get("args")
        first = cmd[0] if isinstance(cmd, (list, tuple)) and cmd else cmd
        if isinstance(first, str) and first.endswith("osascript"):
            raise FileNotFoundError(first)
        return real_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", guarded_run)
