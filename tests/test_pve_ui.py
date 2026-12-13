"""Pannello ProxReporter nella UI di Proxmox (pve_ui/ui_server.py), 13/12/2026."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pve_ui"))
import ui_server as u  # noqa: E402

CONFIG = {
    "client": {"codcli": "70791", "nomecliente": "Domarc"},
    "sftp": {"enabled": True, "port": 22, "password": "x", "password_encrypted": True},
    "smtp": {"host": "a", "password": "y"},
    "survey": {"solo": ["a"]},
}


def test_segreti_mai_restituiti():
    vista = u.config_per_ui(CONFIG)["config"]
    assert vista["sftp"]["password"] == {"segreto": True, "impostato": True}
    assert vista["smtp"]["password"] == {"segreto": True, "impostato": True}


def test_modifica_valida_e_segreto_toglie_il_segno_cifrato():
    nuovo = u.applica_modifiche(CONFIG, {"sftp.port": 2222, "sftp.password": "nuova", "survey.solo": ["b"]})
    assert nuovo["sftp"]["port"] == 2222
    assert nuovo["sftp"]["password"] == "nuova"
    assert nuovo["sftp"]["password_encrypted"] is False
    assert CONFIG["sftp"]["port"] == 22  # l'originale non si tocca


@pytest.mark.parametrize("modifiche", [
    {"smtp.host": "b"},            # sezione centrale
    {"sftp.nuovo": "b"},           # campo inesistente
    {"sftp.port": "22"},           # tipo sbagliato
    {"sftp.enabled": 1},           # bool atteso
    {"sftp.password": ""},         # segreto vuoto
])
def test_modifiche_rifiutate(modifiche):
    with pytest.raises(ValueError):
        u.applica_modifiche(CONFIG, modifiche)


def test_comando_manuale_dal_cron():
    cron = ("0 2 * * * python3 /opt/proxreport/proxmox_core.py --codcli 70791 --nomecliente Domarc "
            "--output-dir /var/log/proxreporter --local --auto-update --config /opt/proxreport/config.json "
            ">> /var/log/proxreporter/cron.log 2>&1")
    cmd = u.comando_manuale(cron)
    assert cmd[0] == "python3" and "--auto-update" not in cmd and cmd[-1] == "/opt/proxreport/config.json"


def test_ticket():
    assert u.estrai_ticket("a=1; PVEAuthCookie=PVE%3Aroot%40pam%3AABC%3A%3Asig") == "PVE:root@pam:ABC::sig"
    assert u.utente_del_ticket("PVE:root@pam:ABC::sig") == "root@pam"
    assert u.estrai_ticket(None) is None
