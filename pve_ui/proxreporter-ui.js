/*
 * ProxReporter — pannello nella UI di Proxmox VE (13/12/2026).
 *
 * Aggiunge al menu del nodo il gruppo «ProxReporter» (Stato, Report,
 * Configurazione). I dati arrivano dal servizio proxreporter-ui sulla porta 8007
 * dello stesso host della UI; per gli altri nodi del cluster inoltra lui.
 *
 * Tecnica presa da ANAS: patch di PVE.node.Config.prototype.initComponent (mai
 * Ext.override) e aggiunta del gruppo allo store e ai savedItems del pannello.
 * Tutto in try/catch: se qualcosa non torna sparisce il menu, Proxmox resta intatto.
 */
(function () {
    'use strict';

    var PORTA = 8007;
    var enc = function (s) { return Ext.String.htmlEncode(s === undefined || s === null ? '' : String(s)); };

    function warn(msg) {
        try { console.warn('[ProxReporter] ' + msg); } catch (e) { /* niente */ }
    }

    function base() {
        return 'https://' + window.location.hostname + ':' + PORTA;
    }

    function url(node, cosa) {
        return base() + '/api/nodes/' + encodeURIComponent(node) + '/' + cosa;
    }

    function avvisoCertificato() {
        return '<p><i class="fa fa-exclamation-triangle warning"></i> Il servizio ProxReporter non risponde. ' +
            'Se è la prima volta da questo browser, apri <a href="' + enc(base()) + '/" target="_blank">' +
            enc(base()) + '</a>, accetta il certificato (è lo stesso di Proxmox) e torna qui con «Aggiorna».</p>';
    }

    // fetch con il cookie di Proxmox; risolve sempre con {ok, status, dati|errore}.
    function chiama(node, cosa, metodo, corpo) {
        var opz = { method: metodo || 'GET', credentials: 'include', headers: {} };
        if (metodo && metodo !== 'GET') {
            opz.headers['X-ProxReporter'] = '1';
        }
        if (corpo !== undefined) {
            opz.headers['Content-Type'] = 'application/json';
            opz.body = JSON.stringify(corpo);
        }
        return fetch(url(node, cosa), opz).then(function (r) {
            return r.json().then(function (j) {
                return { ok: r.ok, status: r.status, dati: j, errore: j && j.errore };
            }, function () {
                return { ok: false, status: r.status, errore: 'Risposta non leggibile (' + r.status + ')' };
            });
        }, function () {
            return { ok: false, status: 0, rete: true };
        });
    }

    function htmlErrore(r) {
        return r.rete ? avvisoCertificato()
            : '<p><i class="fa fa-times-circle critical"></i> ' + enc(r.errore || ('Errore ' + r.status)) + '</p>';
    }

    function pre(righe) {
        if (!righe || !righe.length) {
            return '<p><i>nessuna riga</i></p>';
        }
        return '<pre style="white-space:pre-wrap;font-size:12px;max-height:320px;overflow:auto;' +
            'border:1px solid #ccc;padding:6px">' + enc(righe.join('\n')) + '</pre>';
    }

    // ---------------------------------------------------------------- Stato --

    function htmlStato(s) {
        var e = s.esecuzione || {};
        var h = '<h3>ProxReporter su ' + enc(s.nodo) + '</h3>';
        h += '<table style="border-spacing:12px 4px">';
        h += '<tr><td>Versione installata</td><td><b>' + enc(s.versione || '—') + '</b></td></tr>';
        h += '<tr><td>Pianificazione (crontab di root)</td><td><code>' + enc(s.cron || 'nessuna riga trovata') + '</code></td></tr>';
        h += '<tr><td>Ultimo report</td><td>' + (s.ultimo_report
            ? enc(s.ultimo_report.data.replace('T', ' ')) + ' · ' + enc(s.ultimo_report.file) : '—') + '</td></tr>';
        if (e.trovata) {
            var icona = !e.conclusa ? 'fa-hourglass-half'
                : e.errori ? 'fa-times-circle critical'
                    : e.avvisi ? 'fa-exclamation-triangle warning' : 'fa-check-circle good';
            var esito = !e.conclusa ? 'non conclusa (in corso o interrotta)'
                : e.errori ? e.errori + ' errori, ' + e.avvisi + ' avvisi'
                    : e.avvisi ? e.avvisi + ' avvisi' : 'senza avvisi';
            h += '<tr><td>Ultima esecuzione</td><td><i class="fa ' + icona + '"></i> ' + enc(e.inizio) +
                ' → ' + enc(e.fine || '…') + ' · <b>' + enc(esito) + '</b></td></tr>';
        } else {
            h += '<tr><td>Ultima esecuzione</td><td>nessuna traccia in proxreporter.log</td></tr>';
        }
        h += '<tr><td>Heartbeat</td><td>' + enc(s.heartbeat && s.heartbeat.data ? s.heartbeat.data.replace('T', ' ') : '—') + '</td></tr>';
        h += '</table>';
        var m = s.manuale || {};
        if (m.in_corso || (m.coda && m.coda.length)) {
            h += '<h4>' + (m.in_corso ? '<i class="fa fa-refresh fa-spin"></i> Esecuzione manuale in corso'
                : 'Ultima esecuzione manuale (' + enc((m.avviata || '').replace('T', ' ')) + ')') + '</h4>' + pre(m.coda);
        }
        if (e.righe_avviso && e.righe_avviso.length) {
            h += '<h4>Avvisi ed errori dell\'ultima esecuzione</h4>' + pre(e.righe_avviso);
        }
        h += '<h4>Ultime righe dell\'heartbeat</h4>' + pre(s.heartbeat && s.heartbeat.coda);
        return h;
    }

    function pannelloStato(node) {
        var timer = null;
        var p;
        var carica = function () {
            if (!p || p.isDestroyed) { return; }
            chiama(node, 'stato').then(function (r) {
                if (!p || p.isDestroyed) { return; }
                p.setHtml(r.ok ? htmlStato(r.dati) : htmlErrore(r));
                var inCorso = r.ok && r.dati.manuale && r.dati.manuale.in_corso;
                var btn = p.down('#esegui');
                if (btn) { btn.setDisabled(!!inCorso); }
                clearTimeout(timer);
                if (inCorso) { timer = setTimeout(carica, 3000); }
            });
        };
        p = Ext.create('Ext.panel.Panel', {
            bodyPadding: 12,
            scrollable: true,
            html: 'Caricamento…',
            tbar: [
                { text: 'Aggiorna', iconCls: 'fa fa-refresh', handler: carica },
                {
                    text: 'Esegui ora', itemId: 'esegui', iconCls: 'fa fa-play',
                    handler: function () {
                        Ext.Msg.confirm('Esegui ora', 'Lanciare adesso ProxReporter su ' + enc(node) +
                            '? Genera il report e lo invia come fa il giro notturno (senza aggiornamento automatico).',
                        function (b) {
                            if (b !== 'yes') { return; }
                            chiama(node, 'esegui', 'POST').then(function (r) {
                                if (!r.ok) { Ext.Msg.alert('Esegui ora', r.rete ? avvisoCertificato() : enc(r.errore || r.dati.messaggio)); }
                                carica();
                            });
                        });
                    },
                },
            ],
            listeners: {
                afterrender: carica,
                destroy: function () { clearTimeout(timer); },
            },
        });
        return p;
    }

    // --------------------------------------------------------------- Report --

    function pannelloReport(node) {
        var sorgente = function () { return url(node, 'report') + '?t=' + Date.now(); };
        var p = Ext.create('Ext.panel.Panel', {
            layout: 'fit',
            tbar: [
                { text: 'Aggiorna', iconCls: 'fa fa-refresh', handler: function () { p.down('#cornice').getEl().dom.src = sorgente(); } },
                { text: 'Apri in una scheda', iconCls: 'fa fa-external-link', handler: function () { window.open(sorgente(), '_blank'); } },
                '->',
                { xtype: 'box', html: '<span style="opacity:.7">Se resta vuoto: ' + avvisoCertificato().replace(/<\/?p>/g, '') + '</span>' },
            ],
            items: [{
                xtype: 'component', itemId: 'cornice',
                autoEl: { tag: 'iframe', src: sorgente(), style: 'border:0;width:100%;height:100%;background:#fff' },
            }],
        });
        return p;
    }

    // ------------------------------------------------------- Configurazione --

    function campo(sezione, chiave, valore, bloccato) {
        var nome = sezione + '.' + chiave;
        var comune = { name: nome, fieldLabel: chiave, labelWidth: 230, disabled: bloccato, anchor: '100%' };
        if (valore && typeof valore === 'object' && valore.segreto) {
            return Ext.apply(comune, {
                xtype: 'textfield', inputType: 'password', value: '',
                emptyText: valore.impostato ? 'impostata — scrivi qui per sostituirla' : 'non impostata',
                prSegreto: true,
            });
        }
        if (typeof valore === 'boolean') {
            return Ext.apply(comune, { xtype: 'checkbox', checked: valore, inputValue: true, uncheckedValue: false, prTipo: 'bool' });
        }
        if (typeof valore === 'number') {
            return Ext.apply(comune, { xtype: 'numberfield', value: valore, allowDecimals: false, prTipo: 'int' });
        }
        if (Ext.isArray(valore)) {
            return Ext.apply(comune, { xtype: 'textfield', value: valore.join(', '), prTipo: 'lista', emptyText: 'valori separati da virgola' });
        }
        return Ext.apply(comune, { xtype: 'textfield', value: valore });
    }

    function campiSezione(prefisso, obj, bloccato) {
        var out = [];
        Ext.Object.each(obj, function (k, v) {
            if (v && typeof v === 'object' && !Ext.isArray(v) && !v.segreto) {
                out.push({ xtype: 'fieldset', title: k, collapsible: true, items: campiSezione(prefisso + '.' + k, v, bloccato) });
            } else {
                out.push(campo(prefisso, k, v, bloccato));
            }
        });
        return out;
    }

    function pannelloConfig(node) {
        var form;
        var costruisci = function (dati) {
            form.removeAll();
            var centrali = dati.centrali || [];
            Ext.Object.each(dati.config, function (sez, obj) {
                if (!obj || typeof obj !== 'object' || Ext.isArray(obj)) { return; }
                var bloccata = centrali.indexOf(sez) >= 0;
                form.add({
                    xtype: 'fieldset',
                    title: enc(sez) + (bloccata ? ' <i class="fa fa-lock"></i> dal file centrale, qui solo in lettura' : ''),
                    collapsible: true,
                    collapsed: bloccata,
                    items: campiSezione(sez, obj, bloccata),
                });
            });
        };
        var carica = function () {
            chiama(node, 'config').then(function (r) {
                if (form.isDestroyed) { return; }
                if (r.ok) { costruisci(r.dati); } else { form.removeAll(); form.add({ xtype: 'box', html: htmlErrore(r) }); }
            });
        };
        var salva = function () {
            var modifiche = {};
            form.getForm().getFields().each(function (f) {
                if (f.isDisabled() || !f.isDirty()) { return; }
                var v = f.getValue();
                if (f.prSegreto) { if (!v) { return; } } else if (f.prTipo === 'lista') {
                    v = Ext.Array.filter(Ext.Array.map(String(v || '').split(','), Ext.String.trim), function (x) { return x !== ''; });
                } else if (f.prTipo === 'bool') { v = !!v; }
                modifiche[f.getName()] = v;
            });
            var nomi = Ext.Object.getKeys(modifiche);
            if (!nomi.length) { Ext.Msg.alert('Configurazione', 'Nessun campo cambiato.'); return; }
            Ext.Msg.confirm('Salva configurazione', 'Cambiare su ' + enc(node) + ':<br><b>' + nomi.map(enc).join('<br>') +
                '</b><br><br>Prima di scrivere si salva una copia di config.json.', function (b) {
                if (b !== 'yes') { return; }
                chiama(node, 'config', 'PUT', { modifiche: modifiche }).then(function (r) {
                    if (r.ok) {
                        Ext.Msg.alert('Configurazione', 'Salvata. Copia della versione precedente: ' + enc(r.dati.copia));
                        costruisci(r.dati);
                    } else {
                        Ext.Msg.alert('Configurazione', r.rete ? avvisoCertificato() : enc(r.errore));
                    }
                });
            });
        };
        form = Ext.create('Ext.form.Panel', {
            bodyPadding: 12,
            scrollable: true,
            tbar: [
                { text: 'Ricarica', iconCls: 'fa fa-refresh', handler: carica },
                { text: 'Salva', iconCls: 'fa fa-save', handler: salva },
                '->',
                { xtype: 'box', html: '<span style="opacity:.7">Le sezioni col lucchetto le riscrive il file centrale a ogni esecuzione.</span>' },
            ],
            listeners: { afterrender: carica },
        });
        return form;
    }

    // ---------------------------------------------------------------- Menu --

    var VOCI = [
        { itemId: 'proxreporter-stato', text: 'Stato', iconCls: 'fa fa-heartbeat', crea: pannelloStato },
        { itemId: 'proxreporter-report', text: 'Report', iconCls: 'fa fa-file-text-o', crea: pannelloReport },
        { itemId: 'proxreporter-config', text: 'Configurazione', iconCls: 'fa fa-cogs', crea: pannelloConfig },
    ];

    function inietta(cfg) {
        var store = cfg && cfg.store;
        var saved = cfg && cfg.savedItems;
        var node = cfg && cfg.pveSelNode && cfg.pveSelNode.data && cfg.pveSelNode.data.node;
        if (!store || typeof store.getRoot !== 'function' || !saved || !node) {
            throw new Error('struttura del pannello nodo non riconosciuta');
        }
        var root = store.getRoot();
        if (root.findChild('id', 'proxreporter', false)) { return; }
        var gruppo = Ext.create('Ext.data.TreeModel', {
            id: 'proxreporter', text: 'ProxReporter', iconCls: 'fa fa-file-text', leaf: false, expanded: true,
        });
        root.appendChild(gruppo);
        Ext.Array.each(VOCI, function (v) {
            saved[v.itemId] = {
                xtype: 'panel', itemId: v.itemId, title: 'ProxReporter — ' + v.text, iconCls: v.iconCls,
                layout: 'fit', border: 0,
                // il contenuto si crea quando la voce si apre (e di nuovo se Proxmox
                // ricrea la card): niente chiamate finché non serve
                listeners: { afterrender: function (c) { if (!c.items.getCount()) { c.add(v.crea(node)); } } },
            };
            gruppo.appendChild(Ext.create('Ext.data.TreeModel', { id: v.itemId, text: v.text, iconCls: v.iconCls, leaf: true }));
        });
    }

    try {
        if (typeof PVE === 'undefined' || !PVE.node || !PVE.node.Config
            || typeof PVE.node.Config.prototype.initComponent !== 'function') {
            throw new Error('PVE.node.Config non disponibile');
        }
        var proto = PVE.node.Config.prototype;
        if (proto.proxreporterMenuPatched) { return; }
        var orig = proto.initComponent;
        proto.initComponent = function () {
            orig.apply(this, arguments);
            try { inietta(this); } catch (e) { warn('menu non iniettato: ' + (e && e.message)); }
        };
        proto.proxreporterMenuPatched = true;
    } catch (e) {
        warn('patch disattivata: ' + (e && e.message));
    }
})();
