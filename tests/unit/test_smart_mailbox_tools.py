"""Server tools for smart mailboxes, and the field diagnostic script.

The plist is never read nor written here: ``read_smart_mailboxes`` and
``write_smart_mailboxes`` are replaced in the server namespace, so these tests
exercise the tool contract (validation, lookup, error mapping) and nothing on
disk.
"""

from __future__ import annotations

from typing import Any

import pytest

from apple_mail_mcp import diagnostic, server
from apple_mail_mcp.smart_mailboxes import (
    MailIsRunningError,
    SmartMailboxError,
    build_folder,
    build_smart_mailbox,
)


def _box(name: str) -> dict[str, Any]:
    return build_smart_mailbox(name=name, criteria=[{"field": "from", "value": "acme.com"}])


class _Store:
    """In-memory stand-in for the plist, recording each write."""

    def __init__(self, boxes: list[dict[str, Any]]) -> None:
        self.boxes = boxes
        self.writes: list[list[dict[str, Any]]] = []

    def read(self) -> list[dict[str, Any]]:
        return self.boxes

    def write(self, boxes: list[dict[str, Any]]) -> dict[str, Any]:
        self.writes.append(boxes)
        return {"backup": "/backup.plist", "count": len(boxes)}


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    folder = build_folder("Clients")
    folder["MailboxChildren"] = [_box("Acme"), _box("Beta")]
    s = _Store([_box("Solo"), _box("Twin"), _box("Twin"), folder])
    monkeypatch.setattr(server, "read_smart_mailboxes", s.read)
    monkeypatch.setattr(server, "write_smart_mailboxes", s.write)
    return s


class TestSmartMailboxErrorMapping:
    def test_mail_running_has_its_own_type(self) -> None:
        out = server._smart_mailbox_error("x", MailIsRunningError("ouvert"))
        assert out == {"success": False, "error": "ouvert", "error_type": "mail_is_running"}

    def test_smart_mailbox_error_is_validation(self) -> None:
        out = server._smart_mailbox_error("x", SmartMailboxError("vide"))
        assert out["error_type"] == "validation_error"

    def test_other_error_is_unknown(self) -> None:
        out = server._smart_mailbox_error("x", ValueError("boom"))
        assert out == {"success": False, "error": "boom", "error_type": "unknown"}


class TestListSmartMailboxes:
    def test_lists_root_entries(self, store: _Store) -> None:
        out = server.list_smart_mailboxes()
        assert out["success"] is True
        assert out["count"] == 4
        assert out["smart_mailboxes"][3]["type"] == "folder"

    def test_read_failure_is_mapped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom() -> list[dict[str, Any]]:
            raise SmartMailboxError("plist illisible")

        monkeypatch.setattr(server, "read_smart_mailboxes", boom)
        out = server.list_smart_mailboxes()
        assert out["error_type"] == "validation_error"


class TestCreateSmartMailbox:
    def test_creates_inside_parent(self, store: _Store) -> None:
        out = server.create_smart_mailbox(
            name="Gamma", criteria=[{"field": "subject", "value": "devis"}], parent="Clients"
        )
        assert out["success"] is True
        assert out["parent"] == "Clients"
        assert out["backup"] == "/backup.plist"
        assert len(store.writes) == 1

    def test_empty_criteria_is_refused_without_write(self, store: _Store) -> None:
        out = server.create_smart_mailbox(name="Vide", criteria=[])
        assert out["error_type"] == "validation_error"
        assert store.writes == []

    def test_mail_running_is_reported(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(boxes: list[dict[str, Any]]) -> dict[str, Any]:
            raise MailIsRunningError("Mail est ouvert")

        monkeypatch.setattr(server, "write_smart_mailboxes", refuse)
        out = server.create_smart_mailbox(
            name="Gamma", criteria=[{"field": "from", "value": "x.fr"}]
        )
        assert out["error_type"] == "mail_is_running"

    def test_rate_limited(self, store: _Store, monkeypatch: pytest.MonkeyPatch) -> None:
        limited = {"success": False, "error": "trop", "error_type": "rate_limited"}
        monkeypatch.setattr(server, "check_rate_limit", lambda op, params: limited)
        out = server.create_smart_mailbox(
            name="Gamma", criteria=[{"field": "from", "value": "x.fr"}]
        )
        assert out == limited
        assert store.writes == []


class TestUpdateSmartMailbox:
    def test_requires_id_or_name(self, store: _Store) -> None:
        out = server.update_smart_mailbox(new_name="X")
        assert out["error_type"] == "validation_error"

    def test_requires_something_to_change(self, store: _Store) -> None:
        out = server.update_smart_mailbox(name="Solo")
        assert out["error_type"] == "validation_error"
        assert store.writes == []

    def test_not_found(self, store: _Store) -> None:
        out = server.update_smart_mailbox(name="Absente", new_name="X")
        assert out["error_type"] == "not_found"

    def test_ambiguous_name_is_refused(self, store: _Store) -> None:
        out = server.update_smart_mailbox(name="Twin", new_name="X")
        assert out["error_type"] == "ambiguous"
        assert len(out["candidates"]) == 2
        assert store.writes == []

    def test_rename_and_replace_criteria_keep_the_id(self, store: _Store) -> None:
        nested = store.boxes[3]["MailboxChildren"][0]
        box_id = nested["MailboxID"]
        out = server.update_smart_mailbox(
            mailbox_id=box_id,
            new_name="Acme SAS",
            criteria=[{"field": "to", "value": "acme.com"}],
            match_logic="any",
        )
        assert out["success"] is True
        assert out["smart_mailbox"]["id"] == box_id
        assert out["smart_mailbox"]["name"] == "Acme SAS"
        assert len(store.writes) == 1

    def test_blank_new_name_is_validation(self, store: _Store) -> None:
        out = server.update_smart_mailbox(name="Solo", new_name="   ")
        assert out["error_type"] == "validation_error"
        assert store.writes == []


class TestDeleteSmartMailbox:
    def test_requires_id_or_name(self, store: _Store) -> None:
        out = server.delete_smart_mailbox()
        assert out["error_type"] == "validation_error"

    def test_not_found(self, store: _Store) -> None:
        out = server.delete_smart_mailbox(mailbox_id="absent")
        assert out["error_type"] == "not_found"

    def test_ambiguous_name_is_refused(self, store: _Store) -> None:
        out = server.delete_smart_mailbox(name="Twin")
        assert out["error_type"] == "ambiguous"
        assert store.writes == []

    def test_folder_deletion_reports_children(self, store: _Store) -> None:
        out = server.delete_smart_mailbox(name="Clients")
        assert out["success"] is True
        assert out["also_removed"] == ["Acme", "Beta"]
        assert [b["MailboxName"] for b in store.writes[0]] == ["Solo", "Twin", "Twin"]

    def test_write_failure_is_mapped(
        self, store: _Store, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def refuse(boxes: list[dict[str, Any]]) -> dict[str, Any]:
            raise OSError("disque plein")

        monkeypatch.setattr(server, "write_smart_mailboxes", refuse)
        out = server.delete_smart_mailbox(name="Solo")
        assert out["error_type"] == "unknown"


class _FakeConnector:
    accounts: list[dict[str, Any]] = []
    accounts_error: Exception | None = None
    inbox = "INBOX"
    warnings: list[str] = []
    mailboxes: list[dict[str, Any]] | Exception = [{"name": "INBOX"}]
    messages: list[dict[str, Any]] | Exception = [{"id": "1"}]

    def list_accounts(self) -> list[dict[str, Any]]:
        if self.accounts_error:
            raise self.accounts_error
        return self.accounts

    def resolve_inbox_name(self, account: str, on_warning: Any) -> str:
        for w in self.warnings:
            on_warning(w)
        return self.inbox

    def list_mailboxes(self, account: str) -> list[dict[str, Any]]:
        if isinstance(self.mailboxes, Exception):
            raise self.mailboxes
        return self.mailboxes

    def search_messages(self, account: str, limit: int) -> list[dict[str, Any]]:
        if isinstance(self.messages, Exception):
            raise self.messages
        return self.messages


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> type[_FakeConnector]:
    class Fake(_FakeConnector):
        pass

    monkeypatch.setattr("apple_mail_mcp.mail_connector.AppleMailConnector", Fake)
    return Fake


_ACCOUNT = {"id": "uuid-1", "name": "Pro", "account_type": "imap", "enabled": True}


class TestDiagnostic:
    def test_healthy_account_returns_zero(
        self, fake: type[_FakeConnector], capsys: pytest.CaptureFixture[str]
    ) -> None:
        fake.accounts = [_ACCOUNT]
        assert diagnostic.main() == 0
        assert "Tous les comptes répondent" in capsys.readouterr().out

    def test_account_listing_failure(self, fake: type[_FakeConnector]) -> None:
        fake.accounts_error = RuntimeError("refus")
        assert diagnostic.main() == 1

    def test_no_account(self, fake: type[_FakeConnector]) -> None:
        fake.accounts = []
        assert diagnostic.main() == 1

    def test_anomalies_are_reported(
        self, fake: type[_FakeConnector], capsys: pytest.CaptureFixture[str]
    ) -> None:
        fake.accounts = [_ACCOUNT]
        fake.warnings = ["boîte devinée"]
        fake.inbox = "Boîte de réception"
        fake.messages = []
        assert diagnostic.main() == 1
        out = capsys.readouterr().out
        assert "boîte devinée" in out
        assert "n'est pas dans la liste" in out
        assert "aucun message" in out

    def test_reader_failures_are_reported(
        self, fake: type[_FakeConnector], capsys: pytest.CaptureFixture[str]
    ) -> None:
        fake.accounts = [_ACCOUNT]
        fake.mailboxes = RuntimeError("timeout")
        fake.messages = RuntimeError("timeout")
        assert diagnostic.main() == 1
        out = capsys.readouterr().out
        assert "dossiers illisibles" in out
        assert "recherche en échec" in out
