# CONTEXT.md — Proxreporter

Fonte per il codice esistente: README.md. Repo ~/Progetti/Proxreporter,
censimento ~/Progetti/MAPPA-PROGETTI.html; logica del portale in DA-Proxmox,
~/Progetti/DA-Proxmox/CONTEXT.md. Segreti solo ACCESSI.md e vault esterno.

Pubblicato19/10/2026 con autorizzazione di Riccardo: main541df27, PR2integrata.
Sviluppo coordinato da DA-Link: esecutore remoto su base
Linux, worktree ~/.codex/worktrees/proxreporter-remoto-20261019,
ramo codex/esecutore-remoto-20261019 da origin/maincf78d19. Primario intatto.
Nuovo remote_runner.py: configure acquisisce credenziali solo localmente;
run esegue run_report per più host in serie sotto lock; config e chiavi0600,
chiavi host SSH strict. Nessun fallback locale, modifica notifiche nodi,
sync config centrale o auto-update durante il report. Percorso locale invariato.
Report esistenti riusati; nessuna installazione di codice sui nodi remoti.

Verifica: scripts/controlla.sh,141test verdi, compilazione Python verde.
Due host simulati e prosecuzione dopo guasto, priorità SSH, policy strict,
configurazione cifrata/rerun/permessi e nessun segreto negli errori verificati.
Nessun host reale interrogato. Manca collaudo base Linux con due host del laboratorio.
Survey_audit.py resta locale: va separato esecutore/destinazione e verificato
arruolamento/stato per host prima di offrirlo come survey remota.
Configurazione password/SFTP conserva il contratto precedente; migrazione
account SFTP comune per cliente è la tappa C2, non inclusa.

Cancello: bash scripts/controlla.sh con .venv Python3.13 e requirements.txt+pytest.
Piano coordinatore: worktree DA-Link da-link-rilievi-20261019,
docs/superpowers/plans/2026-10-19-configuratore-diretto.md.

Generatore Manager pubblicato su dev/live254a77b; DA-Linkd9e04d5 in servizio.
Consegna restante nello stesso piano DA-Link, sezione “Consegna all’altro agente”.
Il report è pubblicato; la survey remota e il collaudo su host reali sono aperti.

19/10 sera, 2.22.0 (ramo claude/esito-raccolta): accessi.json da DA-Link senza domande,
fiducia alla prima chiave, esito.json per host + gancio dopo-raccolta. Contratto dei
codici in ESITI (remote_runner.py) = DA-Link dalink/catalogo/esiti_componente.py: si
aggiunge, non si rinomina. Il Manager scarica il commit fissato in RIFERIMENTO.

## Dal censimento (20/10/2026)

Report e audit sui nodi Proxmox dei clienti: CSV/HTML, SFTP, GELF, heartbeat orario, monitor hardware (SMART, RAID, ECC).
Stato: **manutenzione**. Si installa e **si auto-aggiorna dal repo GitHub**: archiviare il repo romperebbe i clienti.

## Pannello nella UI di Proxmox (13/12/2026, ramo `pve-ui`)

`pve_ui/`: menu «ProxReporter» nella UI (Stato/Esegui ora, Report, Configurazione) +
servizio `proxreporter-ui` su :8007 che verifica il ticket PVE con pveproxy locale.
Acceso su DA-PX-01…05 con `/opt/proxreport-ui/installa-ui.sh attiva`; copie del template
in `/root/index.html.tpl.bak-*`; hook apt `/etc/apt/apt.conf.d/80proxreporter-ui`.
**Non è su main** (main = rilascio ai clienti): fonderlo solo col sì di Riccardo.
Spegnere su un nodo: `/opt/proxreport-ui/installa-ui.sh disattiva`.
Resa nella UI di DA-PX-01 verificata da Riccardo il 13/12 («Sì, funziona»).
Trappole: il browser può chiedere di accettare il certificato anche per :8007 (il
pannello mostra il link); «Esegui ora» non provato dal vivo (manda il report vero).

- 13/12: pannello nella UI acceso anche a DTS (DTS-PX-UP, DTS-PX-DOWN, DTS-PX-04), dal ramo `pve-ui` copiato a mano; su `main` dalla 2.23.0 (sì di Riccardo, 13/12): i clienti ricevono la cartella `pve_ui/` ma niente si accende da solo.
