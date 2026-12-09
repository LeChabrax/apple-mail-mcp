"""Lancement masque de Mail.app avant tout AppleScript."""

from unittest.mock import MagicMock, patch

import pytest

from apple_mail_mcp.mail_connector import AppleMailConnector

pytestmark = pytest.mark.real_mail_launch


def _commandes(mock_run: MagicMock) -> list[list[str]]:
    return [c.args[0] for c in mock_run.call_args_list]


@patch("subprocess.run")
def test_mail_deja_ouvert_aucun_lancement(mock_run: MagicMock) -> None:
    mock_run.return_value = MagicMock(returncode=0, stdout="ok", stderr="")
    AppleMailConnector(timeout=5)._run_applescript("x")
    assert not any(c[0] == "/usr/bin/open" for c in _commandes(mock_run))


@patch("apple_mail_mcp.mail_connector.time.sleep", lambda s: None)
@patch("subprocess.run")
def test_mail_ferme_lance_masque_avant_le_script(mock_run: MagicMock) -> None:
    pgrep = iter([1, 0])  # ferme, puis lance

    def faux_run(cmd: list[str], **kw: object) -> MagicMock:
        if cmd[0] == "/usr/bin/pgrep":
            return MagicMock(returncode=next(pgrep))
        return MagicMock(returncode=0, stdout="ok", stderr="")

    mock_run.side_effect = faux_run
    AppleMailConnector(timeout=5)._run_applescript("x")
    cmds = _commandes(mock_run)
    ouverture = cmds.index(["/usr/bin/open", "-g", "-j", "-b", "com.apple.mail"])
    script = cmds.index(["/usr/bin/osascript", "-"])
    masquage = next(
        i for i, c in enumerate(cmds) if "set visible" in " ".join(c)
    )
    assert ouverture < masquage < script


def test_detection_vise_l_executable() -> None:
    from apple_mail_mcp import mail_connector

    assert mail_connector._MAIL_EXECUTABLE_PATTERN.endswith("MacOS/Mail$")

