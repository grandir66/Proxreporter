# Changelog

## 2026-12-13 — pannello nella UI di Proxmox (ramo `pve-ui`, non su main)

- Nuova cartella `pve_ui/`: gruppo «ProxReporter» nel menu del nodo (Stato con «Esegui
  ora», Report, Configurazione), servizio `proxreporter-ui` sulla porta 8007 che verifica
  il ticket di Proxmox (Sys.Audit per leggere, Sys.Modify per eseguire e cambiare) e
  inoltra agli altri nodi del cluster. Perché: Riccardo voleva ProxReporter dentro la UI
  di Proxmox, con la tecnica di ANAS ma senza toccare il codice Perl di pveproxy.
- Si accende nodo per nodo con `installa-ui.sh attiva`; i file stanno in
  `/opt/proxreport-ui`, fuori dall'auto-aggiornamento, quindi i clienti non ricevono niente.
  Le sezioni che il file centrale riscrive (syslog, smtp, alerts, hardware_*, pve_monitor)
  sono in sola lettura; i segreti non escono mai, si possono solo sostituire.
- Acceso il 13/12 su DA-PX-01…05 (DA-PX-06 non risponde in ssh).

## 2026-10-19 — 2.22.0, installazione remota in un comando

- `configure` legge gli accessi da `accessi.json` lasciato dal comando unico di
  DA-Link, senza domande, e lo cancella. Perché: al collaudo del 19/10 sulla VM 900 il
  tecnico doveva incollare tre blocchi in ordine e leggere a mano l'impronta di ogni host.
- Fiducia al primo collegamento (decisione di Riccardo, 19/10): la prima chiave vista si
  salva, una chiave cambiata si rifiuta; `dimentica` la fa riprendere dopo una reinstallazione.
- `run` scrive `esito.json` con un codice per host (password rifiutata, chiave cambiata,
  host irraggiungibile…) e chiama `dopo-raccolta`: DA-Link mostra lo stato vero invece di
  «configurato». Le prove usano un server SSH vero su 127.0.0.1.

## 2026-10-19 — esecutore remoto

- Base Linux con raccolte SSH da più host senza installare l’agente su ogni nodo.
  Credenziali acquisite localmente, chiavi host verificate, configurazioni private
  e cifratura facoltativa. Guasti isolati per host e giro serializzato.
- Il percorso remoto esplicito prevale sul rilevamento locale; le notifiche dei
  nodi restano invariate. Il CLI e il profilo locale precedenti sono conservati.
- Survey separata e collaudo su host reali restano aperti, descritti nel README.
