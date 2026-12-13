#!/bin/bash
# ProxReporter — pannello nella UI di Proxmox: installa, rimette, toglie (13/12/2026).
#
#   installa-ui.sh attiva         copia in /opt/proxreport-ui, inietta il JS nella UI,
#                                 servizio proxreporter-ui (porta 8007), hook di apt
#   installa-ui.sh solo-template  rimette JS e riga nel template se un aggiornamento di
#                                 pve-manager li ha tolti (lo chiama l'hook di apt);
#                                 esce sempre 0, non deve mai far fallire apt
#   installa-ui.sh disattiva      toglie tutto, lascia intatti ProxReporter e i suoi dati
#
# Spento di default: si accende nodo per nodo lanciando «attiva» su quel nodo.
# I file stanno fuori da /opt/proxreport apposta: l'auto-aggiornamento di
# ProxReporter fa reset --hard su main e non li tocca.
set -euo pipefail

DEST=/opt/proxreport-ui
PVE_JS_DIR=/usr/share/pve-manager/js
PVE_TPL=/usr/share/pve-manager/index.html.tpl
JS_NOME=proxreporter-ui.js
UNIT=/etc/systemd/system/proxreporter-ui.service
APT_HOOK=/etc/apt/apt.conf.d/80proxreporter-ui
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

riga_script() {
  local h
  h="$(sha256sum "${PVE_JS_DIR}/${JS_NOME}" | cut -c1-12)"
  printf '    <script type="text/javascript" src="/pve2/js/%s?v=%s"></script>' "${JS_NOME}" "${h}"
}

# Mette (o aggiorna) la riga subito dopo pvemanagerlib.js. Il template lo riscrive
# ogni aggiornamento di pve-manager: per questo c'è l'hook di apt.
metti_riga() {
  [ -f "${PVE_TPL}" ] || { echo "proxreporter-ui: ${PVE_TPL} non c'è" >&2; return 1; }
  grep -q 'pvemanagerlib.js' "${PVE_TPL}" || { echo "proxreporter-ui: nel template manca pvemanagerlib.js, non inserisco" >&2; return 1; }
  local riga tmp
  riga="$(riga_script)"
  grep -qF "${riga}" "${PVE_TPL}" && return 0
  tmp="$(mktemp "${PVE_TPL}.XXXXXX")"
  awk -v r="${riga}" -v n="/pve2/js/${JS_NOME}" '
    index($0, n) { next }
    { print }
    /pvemanagerlib\.js/ { print r }
  ' "${PVE_TPL}" > "${tmp}"
  chmod --reference="${PVE_TPL}" "${tmp}"
  mv "${tmp}" "${PVE_TPL}"
  echo "proxreporter-ui: riga del pannello inserita nel template"
}

togli_riga() {
  [ -f "${PVE_TPL}" ] || return 0
  grep -q "/pve2/js/${JS_NOME}" "${PVE_TPL}" || return 0
  local tmp
  tmp="$(mktemp "${PVE_TPL}.XXXXXX")"
  grep -v "/pve2/js/${JS_NOME}" "${PVE_TPL}" > "${tmp}" || true
  chmod --reference="${PVE_TPL}" "${tmp}"
  mv "${tmp}" "${PVE_TPL}"
  echo "proxreporter-ui: riga tolta dal template"
}

copia_js() {
  if ! cmp -s "${DEST}/${JS_NOME}" "${PVE_JS_DIR}/${JS_NOME}"; then
    install -m 0644 "${DEST}/${JS_NOME}" "${PVE_JS_DIR}/${JS_NOME}"
  fi
}

attiva() {
  [ "$(id -u)" = 0 ] || { echo "serve root" >&2; exit 1; }
  command -v pveversion >/dev/null || { echo "non è un nodo Proxmox" >&2; exit 1; }
  [ -d /opt/proxreport ] || { echo "ProxReporter non è installato in /opt/proxreport" >&2; exit 1; }
  python3 -m py_compile "${SRC}/ui_server.py"

  install -d -m 0755 "${DEST}"
  install -m 0644 "${SRC}/ui_server.py" "${DEST}/ui_server.py"
  install -m 0644 "${SRC}/${JS_NOME}" "${DEST}/${JS_NOME}"
  [ "${SRC}" = "${DEST}" ] || install -m 0755 "${SRC}/installa-ui.sh" "${DEST}/installa-ui.sh"
  copia_js
  metti_riga

  cat > "${UNIT}" <<EOF
[Unit]
Description=ProxReporter - pannello nella UI di Proxmox (porta 8007)
After=network-online.target pve-cluster.service pveproxy.service
Wants=pve-cluster.service

[Service]
ExecStart=/usr/bin/python3 ${DEST}/ui_server.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  cat > "${APT_HOOK}" <<EOF
// ProxReporter: rimette il pannello nella UI dopo un aggiornamento di pve-manager.
DPkg::Post-Invoke { "[ -x ${DEST}/installa-ui.sh ] && ${DEST}/installa-ui.sh solo-template || true"; };
EOF
  systemctl daemon-reload
  systemctl enable --quiet proxreporter-ui.service
  systemctl restart proxreporter-ui.service
  sleep 2
  if systemctl is-active --quiet proxreporter-ui.service; then
    echo "proxreporter-ui: servizio attivo su :8007"
  else
    echo "proxreporter-ui: il servizio non è partito, guarda: journalctl -u proxreporter-ui" >&2
    exit 1
  fi
}

solo_template() {
  [ -f "${DEST}/${JS_NOME}" ] || exit 0
  { copia_js && metti_riga; } || logger -t proxreporter-ui "riapplicazione dopo apt fallita: lancia ${DEST}/installa-ui.sh attiva"
  exit 0
}

disattiva() {
  [ "$(id -u)" = 0 ] || { echo "serve root" >&2; exit 1; }
  togli_riga
  rm -f "${PVE_JS_DIR}/${JS_NOME}" "${APT_HOOK}"
  if [ -f "${UNIT}" ]; then
    systemctl disable --now --quiet proxreporter-ui.service || true
    rm -f "${UNIT}"
    systemctl daemon-reload
  fi
  rm -rf "${DEST}"
  echo "proxreporter-ui: tolto"
}

case "${1:-}" in
  attiva) attiva ;;
  solo-template) solo_template ;;
  disattiva) disattiva ;;
  *) echo "uso: $0 attiva|solo-template|disattiva" >&2; exit 2 ;;
esac
