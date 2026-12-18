#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Esegue l'intera analisi nell'ordine giusto e ne scrive un report.

COSA FA.
Lancia gli script di diagnostica uno dopo l'altro, nell'ordine in cui le
loro conclusioni dipendono l'una dall'altra, raccoglie tutto quello che
stampano, salva le figure in una cartella sola e scrive un report in
Markdown: i numeri chiave in testa, poi fase per fase l'output integrale
di ogni script.

PERCHE' L'ORDINE NON E' UN DETTAGLIO.
Due passi prendono un parametro dal passo precedente:
  - la scala temporale della ricerca eventi viene dalla scansione;
  - la soglia in microvolt del confronto a parita' di ampiezza viene dal
    conteggio del carpoforo.
Questi due numeri passano per i file JSON che gli script scrivono con
--json, non per il testo stampato: il testo e' fatto per essere letto da
una persona e cambia formulazione; un JSON si rompe rumorosamente invece
che in silenzio.

COSA NON FA.
Non conclude niente per conto suo. Il report riporta i numeri e il testo
degli script; i verdetti restano quelli che gli script hanno stampato,
con le loro cautele. Un passo che fallisce o che viene saltato resta
scritto nel report come fallito o saltato: un risultato mancante che
sparisce dal rapporto e' peggio di un errore, perche' non si vede.

Uso minimo:
    python diagnostics/analisi_completa.py \\
        --carpoforo raw_data --corto raw_data_corto \\
        --elettrodi raw_data_elettrodi --salta-ore 1

Il risultato finisce in una cartella datata, per esempio
analisi_2026-10-29_1130/, con dentro report.md, figure/, log/ e
riepiloghi/.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

QUI = Path(__file__).resolve().parent
RADICE_PROGETTO = QUI.parent


# --------------------------------------------------------------- PASSO ----
class Passo:
    """Un comando, con il perche' lo si lancia e cosa ci si aspetta."""

    def __init__(self, codice, titolo, comando, spiegazione,
                 json_atteso=None, figura=None, salta_se=None):
        self.codice = codice            # "1.2"
        self.titolo = titolo
        self.comando = [str(x) for x in comando]
        self.spiegazione = spiegazione
        self.json_atteso = json_atteso
        self.figura = figura
        self.salta_se = salta_se        # motivo, se va saltato
        self.esito = None               # "ok" | "errore" | "saltato"
        self.uscita = ""
        self.errori = ""
        self.codice_ritorno = None
        self.secondi = 0.0

    @property
    def fase(self):
        return int(self.codice.split(".")[0])


def esegui(passo, cartella_log, eco=True):
    """Lancia un passo e ne conserva tutto l'output."""
    if passo.salta_se:
        passo.esito = "saltato"
        passo.uscita = f"(saltato: {passo.salta_se})"
        if eco:
            print(f"  [{passo.codice}] {passo.titolo}  -> saltato "
                  f"({passo.salta_se})")
        return passo

    if eco:
        print(f"  [{passo.codice}] {passo.titolo} ...", flush=True)

    avvio = time.time()
    try:
        # NIENTE shell=True: il comando e' gia' una lista di argomenti, e
        # passarlo alla shell significherebbe far interpretare a lei i
        # percorsi con spazi dentro.
        #
        # E NIENTE cwd: i sottoprocessi ereditano la cartella da cui hai
        # lanciato il comando. Forzarla a quella degli script sembrava
        # piu' ordinato, ma le cartelle dei dati le scrivi relative a
        # dove sei tu («--carpoforo raw_data»), e li' non si sarebbero
        # trovate.
        esito = subprocess.run(passo.comando, capture_output=True, text=True)
        passo.codice_ritorno = esito.returncode
        passo.uscita = (esito.stdout or "")
        passo.errori = esito.stderr or ""
        passo.esito = "ok" if esito.returncode == 0 else "errore"

        # GLI AVVISI DI DEPRECAZIONE NON SONO NOTIZIE.
        # pandas avvisa a ogni importazione che un domani vorra'
        # pyarrow: dieci volte nel report, dieci riquadri «stderr» che
        # sembrano guasti e seppelliscono quelli veri. Finiscono nel
        # file di log, che resta integrale, e nel report compaiono solo
        # se il comando e' fallito o se c'e' dell'altro oltre agli
        # avvisi.
        resto = solo_avvisi(passo.errori)
        if passo.errori and (passo.esito == "errore" or resto):
            passo.uscita += "\n--- stderr ---\n" + passo.errori
        elif passo.errori:
            quanti = passo.errori.count("Warning:")
            passo.uscita += (f"\n({quanti} avviso di deprecazione, "
                             if quanti == 1 else
                             f"\n({quanti} avvisi di deprecazione, ")
            passo.uscita += "innocuo: output integrale in log/)" \
                if quanti == 1 else "innocui: output integrale in log/)"
    except Exception as errore:                      # eseguibile mancante
        passo.codice_ritorno = -1
        passo.uscita = f"Impossibile eseguire il comando: {errore}"
        passo.esito = "errore"
    passo.secondi = time.time() - avvio

    cartella_log.mkdir(parents=True, exist_ok=True)
    nome = passo.codice.replace(".", "_")
    (cartella_log / f"{nome}.txt").write_text(
        " ".join(passo.comando) + "\n\n" + passo.uscita
        + ("\n--- stderr ---\n" + passo.errori if passo.errori else ""))

    if eco:
        segno = {"ok": "fatto", "errore": "ERRORE"}[passo.esito]
        print(f"      {segno}, {passo.secondi:.0f} s")
    return passo


def solo_avvisi(testo):
    """Quello che resta di stderr tolti gli avvisi di deprecazione.

    Conservativo di proposito: una riga che non si riconosce come parte
    di un avviso viene restituita, cioe' mostrata. Meglio un riquadro di
    troppo che un errore nascosto.
    """
    innocue = ("Warning:", "warnings.warn", "  import ", "  from ",
               "please provide us feedback", "but was not found",
               "If this would cause problems", "(to allow more performant",
               "Pyarrow will become", "  ", "")
    resto = []
    for riga in testo.splitlines():
        spoglia = riga.strip()
        if not spoglia:
            continue
        if any(spoglia.startswith(x.strip()) or x.strip() in spoglia
               for x in innocue if x.strip()):
            continue
        resto.append(riga)
    return "\n".join(resto)


def leggi_json(percorso):
    """Rilegge un riepilogo; {} se non c'e' o e' illeggibile."""
    try:
        return json.loads(Path(percorso).read_text())
    except Exception:
        return {}


# ----------------------------------------------------------- SEQUENZA ----
def costruisci_fase_1(args, cartelle, python):
    passi = []
    for nome, radice in registrazioni(args):
        passi.append(Passo(
            f"1.{len(passi) + 1}",
            f"Ispezione del formato — {nome}",
            [python, QUI.parent / "registratore" / "ispeziona.py",
             "--radice", radice,
             "--json", cartelle["json"] / f"ispeziona_{chiave(nome)}.json"],
            "Legge i file grezzi e riconosce l'unita' di misura dai dati "
            "stessi. Un file interpretato nell'unita' sbagliata sposta "
            "tutto di un fattore un milione, e nessuna analisi successiva "
            "se ne accorge.",
            json_atteso=cartelle["json"] / f"ispeziona_{chiave(nome)}.json"))

    for nome, radice in registrazioni(args):
        salta = args.salta_ore if nome == "carpoforo" else args.salta_ore
        passi.append(Passo(
            f"1.{len(passi) + 1}",
            f"Integrita' della registrazione — {nome}",
            [python, QUI / "integrita_registrazione.py",
             "--raw-root", radice, "--salta-ore", salta,
             "--json", cartelle["json"] / f"integrita_{chiave(nome)}.json"],
            "Controlla il contatore dei campioni prima di ordinarli, misura "
            "il tratto continuo piu' lungo e verifica se gli eventi si "
            "addensano ai bordi dei buchi: in quel caso non sono eventi, "
            "sono la ripresa dopo un'interruzione.",
            json_atteso=cartelle["json"] / f"integrita_{chiave(nome)}.json"))
    return passi


def costruisci_fase_2(args, cartelle, python):
    comuni = radici_comuni(args) + ["--salta-ore", str(args.salta_ore)]
    return [
        Passo("2.1", "Figura del rumore (deviazione di Allan)",
              [python, QUI / "figura_rumore.py"] + comuni
              + ["--uscita", cartelle["figure"] / "1_rumore.png",
                 "--dpi", args.dpi,
                 "--json", cartelle["json"] / "rumore.json"],
              "Misura come si riduce il rumore mediando su finestre sempre "
              "piu' lunghe. La pendenza di quella curva dice che tipo di "
              "rumore e': -0.5 bianco, 0 flicker 1/f, +0.5 cammino casuale. "
              "Da qui escono il rumore per campione dello strumento e il "
              "rapporto fra preparato e strumento alle varie scale.",
              json_atteso=cartelle["json"] / "rumore.json",
              figura="figure/1_rumore.png"),
        Passo("2.2", "Spettri e stabilita' ora per ora",
              [python, QUI / "figura_spettri.py"] + comuni
              + ["--uscita", cartelle["figure"] / "2_spettri.png",
                 "--dpi", args.dpi,
                 "--json", cartelle["json"] / "spettri.json"],
              "La stessa misura vista in frequenza, in uV/sqrt(Hz), cioe' "
              "l'unita' del datasheet. Serve anche da controllo incrociato: "
              "se la pendenza letta nel tempo e quella letta in frequenza "
              "non concordano, una delle due misure e' sbagliata. Il "
              "pannello B dice se il preparato e' stazionario.",
              json_atteso=cartelle["json"] / "spettri.json",
              figura="figure/2_spettri.png"),
    ]


def costruisci_fase_3(args, cartelle, python):
    """I primi due passi si costruiscono subito, gli altri a runtime.

    La scala temporale e la soglia in microvolt non esistono ancora:
    nascono dai passi 3.1 e 3.3. Per questo la fase 3 viene montata un
    pezzo alla volta dentro `scorri_fase_3`.
    """
    return [
        Passo("3.1", "Scansione delle scale temporali",
              [python, QUI / "eventi_rapidi.py",
               "--raw-root", args.carpoforo, "--salta-ore", args.salta_ore,
               "--scansione",
               "--json", cartelle["json"] / "scansione.json"],
              "Il rilevatore e' accordato su una durata e vede bene solo gli "
              "eventi che durano quanto la finestra. Si provano tutte le "
              "scale e si guarda dove compaiono gli eventi, invece di "
              "indovinare la scala. La scala suggerita e' quella con piu' "
              "eventi fra quelle a sigma basso.",
              json_atteso=cartelle["json"] / "scansione.json"),
    ]


def costruisci_fase_4(args, cartelle, python):
    comuni = radici_comuni(args) + ["--salta-ore", str(args.salta_ore)]
    passi = [
        Passo("4.1", "Figura del segnale",
              [python, QUI / "figura_segnale.py"] + comuni
              + ["--uscita", cartelle["figure"] / "3_segnale.png",
                 "--dpi", args.dpi],
              "Il segnale guardato invece che misurato: le dieci ore a "
              "strisce, una per registrazione e ciascuna sulla propria "
              "scala, un'ora in dettaglio su scala unica, e la "
              "distribuzione dei salti.",
              figura="figure/3_segnale.png"),
        Passo("4.2", "Spettrogramma delle dieci ore",
              [python, QUI / "figura_spettrogramma.py"]
              + radici_comuni(args, con_elettrodi=False)
              + ["--salta-ore", args.salta_ore,
                 "--uscita", cartelle["figure"] / "4_spettrogramma.png",
                 "--dpi", args.dpi,
                 "--json", cartelle["json"] / "spettrogramma.json"],
              "Risponde a «l'attivita' viene a ondate?». Ogni riga di "
              "frequenza e' divisa per la propria mediana nel tempo, con "
              "raggruppamento logaritmico e lisciatura: senza quei due "
              "passaggi ogni cella ha la varianza di un chi quadro a due "
              "gradi di liberta' e il contrasto misurato non distingue il "
              "segnale dal controllo.",
              json_atteso=cartelle["json"] / "spettrogramma.json",
              figura="figure/4_spettrogramma.png"),
    ]
    passi.append(Passo(
        "4.3", "Confronto visivo degli impulsi",
        [python, QUI / "figura_impulsi.py"] + radici_anomalie(args)
        + ["--salta-ore", args.salta_ore,
           "--uscita", cartelle["figure"] / "5_impulsi.png",
           "--dpi", args.dpi],
        "Gli impulsi del carpoforo e quelli del controllo, disegnati "
        "accanto: sovrapposti, le due mediane a confronto, la quota di "
        "impulsi positivi con l'intervallo di confidenza. Il segno non "
        "viene normalizzato, la banda di ampiezza e' comune e il numero "
        "di tracce e' pareggiato.",
        figura="figure/5_impulsi.png",
        salta_se=None if args.elettrodi else
        "serve la registrazione degli elettrodi (--elettrodi)"))
    return passi


def costruisci_fase_5(args, cartelle, python):
    """Le prove di potenza: un test che non trova niente vale solo se ha
    gia' dimostrato di saper trovare qualcosa."""
    return [
        Passo("5.1", "Prova di potenza — integrita'",
              [python, QUI / "integrita_registrazione.py", "--solo-potenza"],
              "Cinque registrazioni finte con eventi noti: il test deve "
              "ritrovarli. Senza questa verifica, «nessun evento» non "
              "distingue un preparato silenzioso da uno strumento cieco."),
        Passo("5.2", "Prova di potenza — anomalie",
              [python, QUI / "anomalie.py", "--raw-root", args.carpoforo,
               "--solo-potenza"],
              "Stessa logica sul rilevatore di impulsi: impulsi iniettati "
              "di ampiezza nota, e si conta quanti ne ritrova."),
        Passo("5.3", "Prova di potenza — origine degli impulsi",
              [python, QUI / "impulsi_origine.py", "--solo-potenza"],
              "Verifica i test di polarita' e durata su popolazioni "
              "costruite apposta, con e senza differenza vera."),
    ]


def scorri_fase_3(args, cartelle, python, cartella_log, eco):
    """La fase 3 si monta mentre va avanti: ogni passo serve al dopo."""
    eseguiti = []

    scansione = costruisci_fase_3(args, cartelle, python)[0]
    eseguiti.append(esegui(scansione, cartella_log, eco))
    riepilogo = leggi_json(scansione.json_atteso)
    finestra = args.finestra_s or riepilogo.get("finestra_consigliata_s")

    # SE LA SCANSIONE NON SUGGERISCE NIENTE, LO SI DICE.
    # Ripiegare su 30 s in silenzio farebbe credere che la scala sia
    # stata scelta: e' solo un valore di comodo, e il report lo scrive.
    da_scansione = (args.finestra_s is None
                    and riepilogo.get("finestra_consigliata_s") is not None)
    if finestra is None:
        finestra = 30.0
    eseguiti.append(esegui(Passo(
        "3.2", f"Ricerca degli eventi su finestre di {finestra:.0f} s",
        [python, QUI / "eventi_rapidi.py", "--raw-root", args.carpoforo,
         "--salta-ore", args.salta_ore, "--finestra-s", finestra,
         "--out-root", cartelle["lavoro"],
         "--json", cartelle["json"] / "eventi.json"],
        "Confronta le mediane di due finestre adiacenti, dopo aver tolto "
        "la deriva e stimato la dispersione dal primo quartile dei "
        "residui: senza queste due precauzioni la deriva gonfia la soglia "
        "e gli eventi veri spariscono. Dice anche se il segnale torna alla "
        "linea di base, che e' cio' che separa un impulso da uno "
        "spostamento del contatto."
        + ("" if da_scansione else
           "  ATTENZIONE: la finestra non viene dalla scansione ma e' un "
           "valore di comodo, perche' la scansione non ha suggerito nulla.")
        + ("  ATTENZIONE: la scansione ha suggerito questa scala, ma su "
           "conteggi troppo piccoli perche' risulti migliore delle altre "
           "credibili: e' un punto di partenza, non una scelta "
           "dimostrata."
           if da_scansione and riepilogo.get("suggerimento_debole") else ""),
        json_atteso=cartelle["json"] / "eventi.json"), cartella_log, eco))

    conteggio = Passo(
        "3.3", "Conteggio a confronto, con soglia locale",
        [python, QUI / "anomalie.py"] + radici_anomalie(args)
        + ["--salta-ore", args.salta_ore, "--soglia-locale",
           "--json", cartelle["json"] / "anomalie.json"],
        "Conta gli impulsi nelle tre registrazioni e li confronta. La "
        "soglia segue la dispersione dei dieci minuti attorno a ogni "
        "punto: con una soglia unica per tutta la registrazione, dove la "
        "deriva e' episodica il test conta la deriva come impulsi. Fa due "
        "passate, una sugli impulsi brevi e una sugli eventi lenti, perche' "
        "la mediana mobile insegue gli eventi lenti e da sola non li "
        "vedrebbe.",
        json_atteso=cartelle["json"] / "anomalie.json")
    eseguiti.append(esegui(conteggio, cartella_log, eco))

    riepilogo = leggi_json(conteggio.json_atteso)
    soglia = args.soglia_uv or riepilogo.get("soglia_comune_suggerita_uV")

    comando = [python, QUI / "anomalie.py"] + radici_anomalie(args) + [
        "--salta-ore", args.salta_ore, "--soglia-locale",
        "--soglia-uv", soglia if soglia else 0,
        "--json", cartelle["json"] / "anomalie_scala_comune.json"]
    if args.pulisci:
        comando.append("--pulisci")
    eseguiti.append(esegui(Passo(
        "3.4",
        "Conteggio alla stessa ampiezza"
        + (f" ({soglia:.2f} uV)" if soglia else ""),
        comando,
        "Rifa' il confronto imponendo a tutte le registrazioni la stessa "
        "soglia in microvolt, quella del carpoforo. Confrontare conteggi "
        "ottenuti a soglie diverse e' l'errore che in questo progetto ha "
        "gia' invertito una conclusione una volta.",
        json_atteso=cartelle["json"] / "anomalie_scala_comune.json",
        salta_se=None if soglia else
        "il passo 3.3 non ha prodotto una soglia da imporre"),
        cartella_log, eco))

    eseguiti.append(esegui(Passo(
        "3.5", "Origine degli impulsi",
        [python, QUI / "impulsi_origine.py"] + radici_anomalie(args)
        + ["--salta-ore", args.salta_ore,
           "--json", cartelle["json"] / "origine.json"],
        "L'unico passo che guarda la NATURA degli impulsi invece del loro "
        "numero: se ciascun controllo e' davvero confrontabile, la "
        "polarita' delle due popolazioni confrontate fra loro (non contro "
        "il 50%), la stessa cosa a parita' di ampiezza, e le durate. "
        "Ricordando il limite: da «A diverso da B» non segue «A e' il "
        "fungo».",
        json_atteso=cartelle["json"] / "origine.json",
        salta_se=None if args.elettrodi else
        "serve la registrazione degli elettrodi (--elettrodi)"),
        cartella_log, eco))

    return eseguiti


# ------------------------------------------------------------ APPOGGIO ----
def chiave(nome):
    return nome.lower().replace(" ", "_")


def registrazioni(args):
    voci = [("carpoforo", args.carpoforo)]
    if args.corto:
        voci.append(("cortocircuito", args.corto))
    if args.elettrodi:
        voci.append(("elettrodi", args.elettrodi))
    return voci


def radici_comuni(args, con_elettrodi=True):
    fuori = ["--raw-root", args.carpoforo]
    if args.corto:
        fuori += ["--corto-root", args.corto]
    if args.elettrodi and con_elettrodi:
        fuori += ["--elettrodi-root", args.elettrodi]
    return fuori


def radici_anomalie(args):
    fuori = ["--raw-root", args.carpoforo]
    if args.corto:
        fuori += ["--corto-root", args.corto]
    if args.elettrodi:
        fuori += ["--elettrodi-root", args.elettrodi]
    return fuori


# -------------------------------------------------------------- REPORT ----
def numeri_chiave(cartelle):
    """La tabella in testa al report, presa dai JSON e da nient'altro.

    Niente di questa tabella e' calcolato qui: sono i numeri che gli
    script hanno scritto. Se un file manca, la riga manca, e si vede.
    """
    righe = []

    # ---- il rumore, cioe' il metro di tutto il resto
    rum = leggi_json(Path(cartelle["json"]) / "rumore.json")
    if rum:
        corta = str(rum.get("scala_corta_s", ""))
        lunga = str(rum.get("scala_lunga_s", ""))
        if rum.get("pendenza_allan_corto") is not None:
            righe.append(("pendenza di Allan, cortocircuito",
                          f"W^{rum['pendenza_allan_corto']:+.2f} "
                          f"(-0.50 = rumore bianco)"))
        righe.append(("pendenza di Allan, carpoforo",
                      f"W^{rum['pendenza_allan_carpoforo']:+.2f}"))
        corto_uv = (rum.get("corto_uV") or {}).get(corta)
        if corto_uv is not None:
            righe.append((f"rumore dello strumento a {corta} s",
                          f"{corto_uv * 1000:.0f} nV"))
        for scala in (corta, lunga):
            r = (rum.get("rapporti") or {}).get(scala)
            if r is not None:
                righe.append((f"carpoforo sopra lo strumento a {scala} s",
                              f"{r:.0f}×"))

    spe = leggi_json(Path(cartelle["json"]) / "spettri.json")
    if spe:
        scarto = abs(spe["pendenza_spettrale_carpoforo"]
                     - spe["pendenza_spettrale_attesa"])
        righe.append(("pendenza spettrale del carpoforo",
                      f"f^{spe['pendenza_spettrale_carpoforo']:+.2f} "
                      f"(attesa dal tempo: "
                      f"f^{spe['pendenza_spettrale_attesa']:+.2f}; "
                      f"differenza {scarto:.2f})"))
        if spe.get("stazionaria") is not None:
            righe.append((
                "il preparato e' stazionario ora per ora",
                ("si'" if spe["stazionaria"] else "NO") +
                f" (dispersione {spe['dispersione_fra_ore']} contro "
                f"{spe['dispersione_attesa_dalla_stima']} della stima)"))

    sgr = leggi_json(Path(cartelle["json"]) / "spettrogramma.json")
    for nome_c, voce in (sgr.get("confronti") or {}).items():
        righe.append((f"spettrogramma contro «{nome_c}»",
                      f"{voce['lettura'].lower()} (mediana "
                      f"{voce['mediana']}×, massimo {voce['massimo']}×)"))

    integ = {}
    for percorso in sorted(Path(cartelle["json"]).glob("integrita_*.json")):
        d = leggi_json(percorso)
        if d:
            integ[percorso.stem.replace("integrita_", "")] = d
    for nome, d in integ.items():
        righe.append((f"{nome}: durata utile", f"{d.get('ore', '?')} h"))
        righe.append((f"{nome}: buchi nella registrazione",
                      f"{d.get('buchi', '?')}"))
        if d.get("durata_mediana_s"):
            soglia = d.get("soglia_uV")
            righe.append((f"{nome}: durata mediana degli eventi (fase 1)",
                          f"{d['durata_mediana_s']:.2f} s su "
                          f"{d.get('eventi', '?')} eventi"
                          + (f", soglia {soglia:.2f} µV" if soglia else "")))

    an = leggi_json(Path(cartelle["json"]) / "anomalie.json")
    for nome, voce in (an.get("registrazioni") or {}).items():
        if not voce:
            continue
        righe.append((f"{nome}: impulsi brevi",
                      f"{voce['impulsi_brevi']} in {voce['ore']} h "
                      f"(soglia {voce['soglia_brevi_uV']:.2f} µV)"))
        if voce.get("ampiezza_mediana_uV"):
            righe.append((f"{nome}: ampiezza degli impulsi",
                          f"da {voce['ampiezza_min_uV']} a "
                          f"{voce['ampiezza_max_uV']} µV, mediana "
                          f"{voce['ampiezza_mediana_uV']}"))

    org = leggi_json(Path(cartelle["json"]) / "origine.json")
    for nome, voce in (org.get("polarita") or {}).items():
        if voce:
            righe.append((f"{nome}: impulsi positivi",
                          f"{100 * voce['quota_positivi']:.0f}%"))
    for nome, durata in (org.get("durata_mediana_s") or {}).items():
        if durata:
            righe.append((f"{nome}: durata mediana degli impulsi",
                          f"{durata:.2f} s"))
    confronto = org.get("carpoforo_contro_elettrodi") or {}
    if confronto.get("p_polarita_tutti") is not None:
        righe.append(("polarita' carpoforo contro elettrodi",
                      f"p = {confronto['p_polarita_tutti']:.2e}"))
    if confronto.get("p_polarita_in_banda") is not None:
        righe.append(("la stessa, a parita' di ampiezza",
                      f"p = {confronto['p_polarita_in_banda']:.2e}"))
    for nome, ok in (org.get("controlli_accoppiati") or {}).items():
        righe.append((f"il controllo «{nome}» e' accoppiato",
                      "si'" if ok else "NO (vedi il passo 3.5)"))

    ev = leggi_json(Path(cartelle["json"]) / "eventi.json")
    if ev.get("soglia_uV") is not None:
        righe.append(("ricerca eventi: finestra e soglia",
                      f"{ev.get('finestra_s', '?')} s, "
                      f"{ev['soglia_uV']} µV"))
    if ev.get("quota_ritorno") is not None:
        righe.append(("eventi che tornano alla linea di base",
                      f"{100 * ev['quota_ritorno']:.0f}%"))
    elif ev:
        # UN PASSO CHE NON CONCLUDE DEVE COMPARIRE LO STESSO.
        # Altrimenti la tabella mostra la soglia usata e tace sul
        # risultato, e sembra che il risultato ci sia.
        motivo = ev.get("motivo") or "motivo non registrato"
        righe.append(("ricerca eventi: esito", f"non conclusa — {motivo}"))

    sca = leggi_json(Path(cartelle["json"]) / "scansione.json")
    if sca.get("suggerimento_debole"):
        righe.append(("scelta della scala temporale",
                      "suggerimento debole: i conteggi sono troppo "
                      "piccoli perche' una scala risulti migliore "
                      "delle altre"))

    return righe


def scrivi_report(passi, args, cartelle, avvio):
    titoli_fase = {
        1: "Fase 1 — I dati sono sani?",
        2: "Fase 2 — Com'e' fatto il rumore",
        3: "Fase 3 — Gli impulsi",
        4: "Fase 4 — Le figure",
        5: "Fase 5 — Prove di potenza",
    }

    r = []
    r.append("# HAUSTORIUM32 — report di analisi")
    r.append("")
    r.append(f"Generato il {avvio:%d/%m/%Y alle %H:%M}.")
    r.append("")
    r.append("| registrazione | cartella |")
    r.append("|---|---|")
    for nome, radice in registrazioni(args):
        r.append(f"| {nome} | `{radice}` |")
    r.append(f"| ore scartate in testa | {args.salta_ore} |")
    r.append("")

    # ---- esito dei passi
    r.append("## Cosa e' stato eseguito")
    r.append("")
    r.append("| passo | esito | durata |")
    r.append("|---|---|---|")
    for p in passi:
        segno = {"ok": "ok", "errore": "**errore**",
                 "saltato": "saltato"}[p.esito]
        r.append(f"| {p.codice} {p.titolo} | {segno} | "
                 f"{p.secondi:.0f} s |")
    r.append("")

    falliti = [p for p in passi if p.esito == "errore"]
    saltati = [p for p in passi if p.esito == "saltato"]
    if falliti or saltati:
        r.append("> **Quello che manca.** ")
        for p in falliti:
            r.append(f"> Il passo {p.codice} e' fallito "
                     f"(codice {p.codice_ritorno}): tutto cio' che doveva "
                     f"dire non e' stato detto, e i passi che ne "
                     f"dipendevano hanno lavorato senza.  ")
        for p in saltati:
            r.append(f"> Il passo {p.codice} e' stato saltato — "
                     f"{p.salta_se}.  ")
        r.append("")

    # ---- numeri chiave
    righe = numeri_chiave(cartelle)
    if righe:
        r.append("## Numeri chiave")
        r.append("")
        r.append("Questi valori sono ripresi tali e quali dai riepiloghi "
                 "scritti dagli script: qui non e' ricalcolato niente, e "
                 "nessuna conclusione e' aggiunta a quelle che gli script "
                 "hanno stampato.")
        r.append("")
        # I CONTEGGI DI QUESTA TABELLA NON SI CONFRONTANO FRA LORO.
        # Ogni registrazione ha la propria soglia, calcolata sul proprio
        # rumore: il cortocircuito ne ha una venticinque volte piu'
        # bassa del carpoforo, quindi conta cose che nel carpoforo non
        # sarebbero nemmeno arrivate alla soglia. Mettere quei numeri in
        # colonna invita proprio al confronto che abbiamo dimostrato
        # fuorviante, percio' la tabella lo dice.
        r.append("> **I conteggi non vanno confrontati fra loro.** Ogni "
                 "registrazione ha la propria soglia, calcolata sul "
                 "proprio rumore, e le soglie differiscono anche di "
                 "venticinque volte: a soglie diverse corrispondono "
                 "popolazioni diverse. Il confronto valido, fatto a "
                 "parita' di ampiezza, sta nell'output dei passi 3.3 e "
                 "3.4, sotto la voce «A PARITA' DI AMPIEZZA».")
        r.append("")
        r.append("| | |")
        r.append("|---|---|")
        for voce, valore in righe:
            r.append(f"| {voce} | {valore} |")
        r.append("")

    # ---- figure
    figure = [p for p in passi if p.figura and p.esito == "ok"]
    if figure:
        r.append("## Figure")
        r.append("")
        for p in figure:
            r.append(f"### {p.titolo}")
            r.append("")
            r.append(f"![{p.titolo}]({p.figura})")
            r.append("")

    # ---- fasi
    for fase in sorted({p.fase for p in passi}):
        r.append(f"## {titoli_fase.get(fase, f'Fase {fase}')}")
        r.append("")
        for p in [x for x in passi if x.fase == fase]:
            r.append(f"### {p.codice} — {p.titolo}")
            r.append("")
            r.append(p.spiegazione)
            r.append("")
            r.append("```")
            r.append(" ".join(abbrevia(x) for x in p.comando))
            r.append("```")
            r.append("")
            if p.esito == "saltato":
                r.append(f"*Saltato: {p.salta_se}.*")
                r.append("")
                continue
            if p.esito == "errore":
                r.append(f"**Il comando e' fallito "
                         f"(codice {p.codice_ritorno}).**")
                r.append("")
            r.append("<details><summary>output integrale</summary>")
            r.append("")
            r.append("```")
            r.append(p.uscita.rstrip())
            r.append("```")
            r.append("")
            r.append("</details>")
            r.append("")

    r.append("---")
    r.append("")
    r.append("I file completi stanno nelle sottocartelle: `log/` l'output "
             "integrale di ogni comando, `riepiloghi/` i numeri in formato "
             "JSON, `figure/` le immagini.")
    r.append("")
    return "\n".join(r)


def abbrevia(pezzo):
    """Nel report i comandi si leggono meglio senza percorsi lunghissimi."""
    for base in (Path.cwd(), RADICE_PROGETTO):
        try:
            return str(Path(pezzo).relative_to(base))
        except Exception:
            continue
    return pezzo


# ---------------------------------------------------------------- MAIN ----
def main():
    p = argparse.ArgumentParser(
        description="Esegue tutta l'analisi e scrive un report")
    p.add_argument("--carpoforo", required=True,
                   help="cartella della registrazione sul preparato vivo")
    p.add_argument("--corto", default=None,
                   help="cartella della registrazione a ingresso "
                        "cortocircuitato")
    p.add_argument("--elettrodi", default=None,
                   help="cartella della registrazione con gli elettrodi nel "
                        "cotone bagnato")
    p.add_argument("--salta-ore", type=float, default=1.0,
                   help="ore da scartare in testa a ogni registrazione: "
                        "l'inserimento degli elettrodi produce un "
                        "transitorio che non e' segnale")
    p.add_argument("--uscita", default=None,
                   help="cartella del risultato; per default una cartella "
                        "datata")
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--fasi", default="1,2,3,4",
                   help="quali fasi eseguire, separate da virgola. La 5 "
                        "sono le prove di potenza, utili quando un test "
                        "non trova niente")
    p.add_argument("--finestra-s", type=float, default=None,
                   help="impone la scala temporale della ricerca eventi "
                        "invece di prenderla dalla scansione")
    p.add_argument("--soglia-uv", type=float, default=None,
                   help="impone la soglia comune in microvolt invece di "
                        "prenderla dal conteggio del carpoforo")
    p.add_argument("--pulisci", action="store_true",
                   help="scrive anche le copie senza impulsi")
    p.add_argument("--silenzioso", action="store_true")
    args = p.parse_args()

    avvio = datetime.now()
    uscita = Path(args.uscita or
                  f"analisi_{avvio:%Y-%m-%d_%H%M}")
    if not uscita.is_absolute():
        uscita = Path.cwd() / uscita
    cartelle = {"base": uscita,
                "figure": uscita / "figure",
                "json": uscita / "riepiloghi",
                "log": uscita / "log",
                "lavoro": uscita / "lavoro"}
    for c in cartelle.values():
        c.mkdir(parents=True, exist_ok=True)

    fasi = {int(x) for x in args.fasi.split(",") if x.strip().isdigit()}
    python = sys.executable or "python3"
    eco = not args.silenzioso

    if eco:
        print("=" * 74)
        print("ANALISI COMPLETA")
        print("=" * 74)
        print(f"  risultato in {uscita}")
        print()

    passi = []
    if 1 in fasi:
        if eco:
            print("Fase 1 — i dati sono sani?")
        for passo in costruisci_fase_1(args, cartelle, python):
            passi.append(esegui(passo, cartelle["log"], eco))
    if 2 in fasi:
        if eco:
            print("Fase 2 — com'e' fatto il rumore")
        for passo in costruisci_fase_2(args, cartelle, python):
            passi.append(esegui(passo, cartelle["log"], eco))
    if 3 in fasi:
        if eco:
            print("Fase 3 — gli impulsi")
        passi += scorri_fase_3(args, cartelle, python, cartelle["log"], eco)
    if 4 in fasi:
        if eco:
            print("Fase 4 — le figure")
        for passo in costruisci_fase_4(args, cartelle, python):
            passi.append(esegui(passo, cartelle["log"], eco))
    if 5 in fasi:
        if eco:
            print("Fase 5 — prove di potenza")
        for passo in costruisci_fase_5(args, cartelle, python):
            passi.append(esegui(passo, cartelle["log"], eco))

    report = cartelle["base"] / "report.md"
    report.write_text(scrivi_report(passi, args, cartelle, avvio))

    if eco:
        falliti = [x for x in passi if x.esito == "errore"]
        print()
        print("=" * 74)
        print(f"  {len(passi)} passi, {len(falliti)} falliti, "
              f"{(datetime.now() - avvio).total_seconds() / 60:.1f} minuti")
        print(f"  report: {report}")
        print("=" * 74)
    sys.exit(1 if any(x.esito == "errore" for x in passi) else 0)


if __name__ == "__main__":
    main()
