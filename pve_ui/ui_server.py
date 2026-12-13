#!/usr/bin/env python3
"""
ProxReporter — servizio per il pannello nella UI di Proxmox (13/12/2026).

Gira sul nodo Proxmox (porta 8007, HTTPS con il certificato di Proxmox) e serve
al pannello «ProxReporter» iniettato nel menu del nodo: stato, ultimo report,
«Esegui ora», configurazione.

Accesso: nessun login proprio. Il browser manda il cookie PVEAuthCookie (stesso
host della UI); il servizio chiede a pveproxy locale i permessi di quel ticket su
/nodes/<nodo>: Sys.Audit per leggere, Sys.Modify per eseguire e cambiare la
configurazione. Le scritture vogliono anche l'Origin della UI di Proxmox (:8006)
e l'intestazione X-ProxReporter (difesa CSRF).

Cluster: il pannello parla sempre col servizio del nodo da cui si naviga; per un
altro nodo questo inoltra la richiesta al servizio di quel nodo (IP da
/etc/pve/.members) con lo stesso cookie, che là viene riverificato.

Solo libreria standard: deve girare su qualunque Proxmox senza pip.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import http.server
import json
import logging
import os
import re
import shlex
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PORT = int(os.environ.get("PROXREPORTER_UI_PORT", "8007"))
PROXREPORT_DIR = Path(os.environ.get("PROXREPORT_DIR", "/opt/proxreport"))
CONFIG_FILE = PROXREPORT_DIR / "config.json"
LOG_DIR = Path(os.environ.get("PROXREPORTER_LOG_DIR", "/var/log/proxreporter"))
PVE_API = os.environ.get("PVE_API", "https://127.0.0.1:8006/api2/json")
MEMBERS = Path("/etc/pve/.members")
UNIT_MANUALE = "proxreporter-manuale"
LOG_MANUALE = LOG_DIR / "manuale.log"

# Sezioni che remote_config.merge_remote_defaults riscrive a ogni esecuzione dal
# file centrale (sftp): modificarle qui non servirebbe, si mostrano in sola lettura.
SEZIONI_CENTRALI = {"syslog", "smtp", "alerts", "hardware_monitoring", "hardware_thresholds", "pve_monitor"}
# Campi segreti: mai restituiti, si possono solo sostituire.
RE_SEGRETO = re.compile(r"(password|secret|token|key)$", re.I)

log = logging.getLogger("proxreporter-ui")


# ---------------------------------------------------------------- accesso ---

_cache_permessi: dict[str, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def _ctx_locale() -> ssl.SSLContext:
    # pveproxy su 127.0.0.1 ha il certificato del nodo, non 127.0.0.1: la
    # connessione è in loopback, la verifica del nome non aggiunge niente.
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def estrai_ticket(cookie_header: str | None) -> str | None:
    if not cookie_header:
        return None
    for parte in cookie_header.split(";"):
        nome, _, valore = parte.strip().partition("=")
        if nome == "PVEAuthCookie" and valore:
            return urllib.parse.unquote(valore)
    return None


def utente_del_ticket(ticket: str) -> str:
    # PVE:<utente>@<realm>:<hex>::<firma>; il nome serve solo al log (il ticket
    # è verificato da pveproxy, non da noi).
    parti = ticket.split(":")
    return parti[1] if len(parti) > 2 else "?"


def permessi(ticket: str, nodo: str) -> dict:
    """Privilegi del ticket su /nodes/<nodo>, chiesti a pveproxy locale. {} = non valido."""
    chiave = hashlib.sha256(f"{ticket}|{nodo}".encode()).hexdigest()
    with _cache_lock:
        hit = _cache_permessi.get(chiave)
        if hit and time.time() - hit[0] < 30:
            return hit[1]
    path = f"/nodes/{nodo}"
    req = urllib.request.Request(
        f"{PVE_API}/access/permissions?path={urllib.parse.quote(path)}",
        headers={"Cookie": "PVEAuthCookie=" + urllib.parse.quote(ticket)},
    )
    try:
        with urllib.request.urlopen(req, context=_ctx_locale(), timeout=5) as r:
            data = json.load(r).get("data") or {}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            data = {}
        else:
            raise
    privs = data.get(path) or {}
    with _cache_lock:
        _cache_permessi[chiave] = (time.time(), privs)
    return privs


def nodo_locale() -> str:
    return socket.gethostname().split(".")[0]


def ip_del_nodo(nodo: str) -> str | None:
    try:
        membri = json.loads(MEMBERS.read_text())
    except (OSError, ValueError):
        return None
    info = (membri.get("nodelist") or {}).get(nodo)
    return info.get("ip") if info else None


# ------------------------------------------------------------------ stato ---

def _coda(path: Path, righe: int, max_byte: int = 400_000) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_byte))
            testo = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return testo.splitlines()[-righe:]


def _mtime(path: Path) -> str | None:
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    except OSError:
        return None


def riga_cron() -> str | None:
    try:
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for riga in out.splitlines():
        if "proxmox_core.py" in riga and not riga.lstrip().startswith("#"):
            return riga.strip()
    return None


def comando_manuale(cron: str | None) -> list[str] | None:
    """Il comando del cron, senza orario, redirezioni e --auto-update."""
    if not cron:
        return None
    campi = shlex.split(cron.split(">>")[0].split(">")[0])
    comando = campi[5:]
    return [c for c in comando if c != "--auto-update"] or None


def ultimo_report() -> Path | None:
    report = sorted(LOG_DIR.glob("*_report.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    return report[0] if report else None


def ultima_esecuzione() -> dict:
    """Dall'ultimo blocco Start…End di proxreporter.log: ora, versione, avvisi ed errori."""
    righe = _coda(LOG_DIR / "proxreporter.log", 3000)
    inizio = max((i for i, r in enumerate(righe) if "Start Execution" in r), default=None)
    if inizio is None:
        return {"trovata": False}
    blocco = righe[inizio:]
    fine = next((r for r in blocco if "End Execution" in r), None)
    avvisi = [r for r in blocco if " - WARNING - " in r or " - ERROR - " in r]
    m = re.search(r"v(\d+\.\d+\.\d+)", blocco[0])
    return {
        "trovata": True,
        "inizio": blocco[0][:19],
        "fine": fine[:19] if fine else None,
        "conclusa": fine is not None,
        "versione": m.group(1) if m else None,
        "errori": sum(1 for r in avvisi if " - ERROR - " in r),
        "avvisi": sum(1 for r in avvisi if " - WARNING - " in r),
        "righe_avviso": avvisi[-15:],
    }


def stato_manuale() -> dict:
    try:
        attivo = subprocess.run(["systemctl", "is-active", UNIT_MANUALE],
                                capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        attivo = "sconosciuto"
    return {"stato": attivo, "in_corso": attivo in ("active", "activating"),
            "avviata": _mtime(LOG_MANUALE), "coda": _coda(LOG_MANUALE, 40)}


def versione_installata() -> str | None:
    try:
        m = re.search(r'__version__\s*=\s*"([^"]+)"', (PROXREPORT_DIR / "version.py").read_text())
        return m.group(1) if m else None
    except OSError:
        return None


def stato() -> dict:
    rep = ultimo_report()
    cron = riga_cron()
    return {
        "nodo": nodo_locale(),
        "versione": versione_installata(),
        "cron": cron,
        "ultimo_report": {"file": rep.name, "data": _mtime(rep)} if rep else None,
        "esecuzione": ultima_esecuzione(),
        "heartbeat": {"data": _mtime(LOG_DIR / "heartbeat.log"),
                      "coda": _coda(LOG_DIR / "heartbeat.log", 25)},
        "manuale": stato_manuale(),
    }


def esegui_ora() -> dict:
    if stato_manuale()["in_corso"]:
        return {"ok": False, "messaggio": "Un'esecuzione manuale è già in corso."}
    comando = comando_manuale(riga_cron())
    if not comando:
        return {"ok": False, "messaggio": "Nessuna riga di ProxReporter nel crontab di root: non so con quali parametri lanciarlo."}
    shell = " ".join(shlex.quote(c) for c in comando) + f" > {shlex.quote(str(LOG_MANUALE))} 2>&1"
    subprocess.run(["systemctl", "reset-failed", UNIT_MANUALE], capture_output=True, timeout=5)
    r = subprocess.run(["systemd-run", f"--unit={UNIT_MANUALE}", "--collect", "--quiet",
                        "/bin/sh", "-c", shell], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        return {"ok": False, "messaggio": "systemd-run non è partito: " + (r.stderr.strip() or str(r.returncode))}
    return {"ok": True, "messaggio": "Esecuzione avviata."}


# --------------------------------------------------------- configurazione ---

def config_per_ui(config: dict) -> dict:
    """La configurazione da mostrare: i segreti diventano {"segreto": True, "impostato": bool}."""
    def maschera(obj):
        out = {}
        for k, v in obj.items():
            if isinstance(v, dict):
                out[k] = maschera(v)
            elif RE_SEGRETO.search(k) and isinstance(v, str):
                out[k] = {"segreto": True, "impostato": bool(v)}
            else:
                out[k] = v
        return out
    return {"config": maschera(config), "centrali": sorted(SEZIONI_CENTRALI)}


def applica_modifiche(config: dict, modifiche: dict) -> dict:
    """modifiche = {"sezione.campo": valore}. Rifiuta sezioni centrali, campi nuovi e tipi diversi."""
    nuovo = copy.deepcopy(config)
    for percorso, valore in modifiche.items():
        parti = percorso.split(".")
        if parti[0] in SEZIONI_CENTRALI:
            raise ValueError(f"{percorso}: la sezione «{parti[0]}» arriva dal file centrale, qui non si cambia")
        nodo = nuovo
        for p in parti[:-1]:
            nodo = nodo.get(p) if isinstance(nodo, dict) else None
            if not isinstance(nodo, dict):
                raise ValueError(f"{percorso}: sezione inesistente")
        campo = parti[-1]
        if campo not in nodo:
            raise ValueError(f"{percorso}: campo inesistente")
        vecchio = nodo[campo]
        if RE_SEGRETO.search(campo):
            if not isinstance(valore, str) or not valore:
                raise ValueError(f"{percorso}: un segreto si sostituisce con un valore non vuoto")
        elif isinstance(vecchio, bool):
            if not isinstance(valore, bool):
                raise ValueError(f"{percorso}: serve vero/falso")
        elif isinstance(vecchio, int):
            if isinstance(valore, bool) or not isinstance(valore, int):
                raise ValueError(f"{percorso}: serve un numero intero")
        elif isinstance(vecchio, list):
            if not isinstance(valore, list) or not all(isinstance(x, str) for x in valore):
                raise ValueError(f"{percorso}: serve una lista di testi")
        elif not isinstance(valore, str):
            raise ValueError(f"{percorso}: serve un testo")
        nodo[campo] = valore
        # Un segreto scritto in chiaro: proxmox_core lo ricifra al prossimo giro;
        # il segno «cifrato» va tolto, altrimenti lo leggerebbe come già cifrato.
        if RE_SEGRETO.search(campo) and f"{campo}_encrypted" in nodo:
            nodo[f"{campo}_encrypted"] = False
    return nuovo


def scrivi_config(config: dict) -> str:
    copia = CONFIG_FILE.with_name(f"config.json.bak-{dt.datetime.now():%Y%m%d-%H%M%S}")
    copia.write_bytes(CONFIG_FILE.read_bytes())
    os.chmod(copia, 0o600)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(config, indent=4, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONFIG_FILE)
    return copia.name


# ------------------------------------------------------------------- HTTP ---

class Gestore(http.server.BaseHTTPRequestHandler):
    server_version = "ProxReporterUI"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # niente log di accesso rumoroso
        pass

    # -- risposte
    def _origini_ammesse(self) -> set[str]:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return {f"https://{host}:8006"}

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin and origin in self._origini_ammesse():
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Vary", "Origin")

    def _json(self, codice: int, dati):
        corpo = json.dumps(dati, ensure_ascii=False).encode()
        self.send_response(codice)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def _testo(self, codice: int, testo: str, tipo="text/html; charset=utf-8", extra=None):
        corpo = testo.encode()
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    # -- accesso
    def _autorizza(self, nodo: str, scrittura: bool) -> str | None:
        """Restituisce l'utente, o None dopo aver già risposto con l'errore."""
        ticket = estrai_ticket(self.headers.get("Cookie"))
        if not ticket:
            self._json(401, {"errore": "Nessun ticket di Proxmox: apri il pannello dalla UI di Proxmox."})
            return None
        if scrittura:
            if self.headers.get("Origin") not in self._origini_ammesse() or self.headers.get("X-ProxReporter") != "1":
                self._json(403, {"errore": "Richiesta di modifica non partita dalla UI di Proxmox."})
                return None
        try:
            privs = permessi(ticket, nodo)
        except Exception as e:  # pveproxy giù o risposta strana: non so → rifiuto
            log.warning("verifica permessi fallita: %s", e)
            self._json(502, {"errore": "Non riesco a verificare il ticket con Proxmox."})
            return None
        if not privs:
            self._json(401, {"errore": "Ticket di Proxmox non valido o scaduto: ricarica la pagina."})
            return None
        serve = "Sys.Modify" if scrittura else "Sys.Audit"
        if not privs.get(serve):
            self._json(403, {"errore": f"Il tuo utente non ha {serve} su /nodes/{nodo}."})
            return None
        return utente_del_ticket(ticket)

    def _inoltra(self, nodo: str, metodo: str, path: str, corpo: bytes | None):
        ip = ip_del_nodo(nodo)
        if not ip:
            self._json(404, {"errore": f"Nodo {nodo} non trovato nel cluster."})
            return
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() in ("cookie", "origin", "x-proxreporter", "content-type")}
        # Origin e Host del nodo remoto: là la difesa CSRF confronta l'Origin con
        # il proprio Host, quindi l'origine si riscrive su quel nodo. La verifica
        # vera resta qui sopra (il ticket) e là (di nuovo il ticket).
        if "Origin" in headers or "origin" in headers:
            headers.pop("origin", None)
            headers["Origin"] = f"https://{ip}:8006"
        req = urllib.request.Request(f"https://{ip}:{PORT}{path}", data=corpo, method=metodo,
                                     headers={**headers, "Host": f"{ip}:{PORT}"})
        try:
            with urllib.request.urlopen(req, context=_ctx_locale(), timeout=20) as r:
                codice, tipo, csp, dati = (r.status, r.headers.get("Content-Type", ""),
                                           r.headers.get("Content-Security-Policy"), r.read())
        except urllib.error.HTTPError as e:
            codice, tipo, csp, dati = (e.code, e.headers.get("Content-Type", ""),
                                       e.headers.get("Content-Security-Policy"), e.read())
        except (urllib.error.URLError, OSError) as e:
            self._json(502, {"errore": f"Il servizio ProxReporter di {nodo} ({ip}:{PORT}) non risponde: {e}"})
            return
        self.send_response(codice)
        self._cors()
        self.send_header("Content-Type", tipo or "application/octet-stream")
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(dati)))
        self.end_headers()
        self.wfile.write(dati)

    # -- metodi
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-ProxReporter")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._gestisci("GET")

    def do_POST(self):
        self._gestisci("POST")

    def do_PUT(self):
        self._gestisci("PUT")

    def _gestisci(self, metodo: str):
        url = urllib.parse.urlsplit(self.path)
        if url.path in ("/", "/ok"):
            # Pagina da aprire una volta per accettare il certificato.
            self._testo(200, "<!doctype html><meta charset=utf-8><title>ProxReporter</title>"
                             "<p>Servizio ProxReporter raggiungibile. Puoi chiudere questa scheda e "
                             "ricaricare la UI di Proxmox.</p>")
            return
        m = re.fullmatch(r"/api/nodes/([A-Za-z0-9.-]+)/(stato|report|esegui|config)", url.path)
        if not m:
            self._json(404, {"errore": "Percorso sconosciuto."})
            return
        nodo, cosa = m.groups()
        lunghezza = int(self.headers.get("Content-Length") or 0)
        corpo = self.rfile.read(lunghezza) if lunghezza else None
        if nodo != nodo_locale():
            self._inoltra(nodo, metodo, self.path, corpo)
            return

        scrittura = metodo != "GET"
        utente = self._autorizza(nodo, scrittura)
        if not utente:
            return
        try:
            if cosa == "stato" and metodo == "GET":
                self._json(200, stato())
            elif cosa == "report" and metodo == "GET":
                rep = ultimo_report()
                if not rep:
                    self._testo(404, "<p>Nessun report ancora generato su questo nodo.</p>")
                    return
                # Il report si apre in un iframe: niente script con l'origine del servizio.
                self._testo(200, rep.read_text(errors="replace"),
                            extra={"Content-Security-Policy": "sandbox allow-popups; frame-ancestors https:"})
            elif cosa == "esegui" and metodo == "GET":
                self._json(200, stato_manuale())
            elif cosa == "esegui" and metodo == "POST":
                esito = esegui_ora()
                log.info("esegui ora da %s su %s: %s", utente, nodo, esito["messaggio"])
                self._json(200 if esito["ok"] else 409, esito)
            elif cosa == "config" and metodo == "GET":
                self._json(200, config_per_ui(json.loads(CONFIG_FILE.read_text())))
            elif cosa == "config" and metodo == "PUT":
                modifiche = json.loads(corpo or b"{}").get("modifiche") or {}
                if not isinstance(modifiche, dict) or not modifiche:
                    self._json(400, {"errore": "Nessuna modifica ricevuta."})
                    return
                try:
                    nuovo = applica_modifiche(json.loads(CONFIG_FILE.read_text()), modifiche)
                except ValueError as e:
                    self._json(400, {"errore": str(e)})
                    return
                copia = scrivi_config(nuovo)
                log.info("configurazione cambiata da %s su %s: %s (copia %s)",
                         utente, nodo, ", ".join(sorted(modifiche)), copia)
                self._json(200, {"ok": True, "copia": copia, **config_per_ui(nuovo)})
            else:
                self._json(405, {"errore": "Metodo non ammesso."})
        except Exception as e:
            log.exception("errore su %s %s", metodo, url.path)
            self._json(500, {"errore": f"Errore interno: {e}"})


def contesto_tls() -> ssl.SSLContext:
    base = Path("/etc/pve/local")
    for cert, chiave in (("pveproxy-ssl.pem", "pveproxy-ssl.key"), ("pve-ssl.pem", "pve-ssl.key")):
        if (base / cert).exists() and (base / chiave).exists():
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(base / cert, base / chiave)
            return ctx
    raise SystemExit("Nessun certificato di Proxmox in /etc/pve/local: il servizio non parte.")


def main():
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(levelname)s %(message)s")
    server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Gestore)
    server.socket = contesto_tls().wrap_socket(server.socket, server_side=True)
    log.info("ProxReporter UI in ascolto su :%d (nodo %s)", PORT, nodo_locale())
    server.serve_forever()


if __name__ == "__main__":
    main()
