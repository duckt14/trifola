# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""
================================================================================
ispeziona.py
Controlla una registrazione, e la ripara se serve
================================================================================

Da usare SEMPRE dopo una registrazione, prima di lanciare le analisi. Dice in
un colpo d'occhio se i dati sono utilizzabili, invece di scoprirlo attraverso
un risultato assurdo tre passaggi piu' avanti.

--------------------------------------------------------------------------------
IL DIFETTO CHE HA MOTIVATO QUESTO STRUMENTO
--------------------------------------------------------------------------------
Il registratore scriveva timestamp_ns come micros() per mille. Ma micros() e'
un contatore a 32 bit che si azzera ogni 71.6 minuti, e preprocess_recording
usa quella colonna COME ASSE DEI TEMPI.

Otto ore di registrazione si accartocciavano quindi in 71 minuti: due blocchi
invece di sedici, campioni lontani ore accostati fra loro, e differenze fra
quei campioni interpretate come gradini da decine di volt.

--------------------------------------------------------------------------------
LA RIPARAZIONE E' ESATTA, NON APPROSSIMATA
--------------------------------------------------------------------------------
I campioni sono scritti nell'ordine in cui arrivano, quindi il contatore e'
monotono a meno dei giri. Ogni volta che diminuisce si aggiunge un giro
intero, cioe' 2^32 x 1000 nanosecondi. Non si stima nulla: si ricostruisce.

Quando il contatore manca o e' irrecuperabile, si ripiega sulla colonna t,
che porta l'orario del computer. Meno preciso sul passo fra campioni, ma
corretto sull'arco.

USO
    python ispeziona.py                      ispeziona raw_data
    python ispeziona.py --ripara             ripara in raw_data_riparato
    python ispeziona.py --radice altra_cartella
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "diagnostics"))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402

import numpy as np
import pandas as pd

GIRO_MICROS_NS = 2**32 * 1000      # un giro completo di micros(), in ns

# L'unita' dei file si RICONOSCE invece di assumerla.
#
# Il registratore ha scritto microvolt fino a una certa versione e volt dopo.
# Convertire due volte, o non convertire affatto, produce numeri sbagliati di
# un fattore un milione, e l'errore si manifesta solo tre passaggi piu'
# avanti sotto forma di gradini da centinaia di megavolt.
#
# La distinzione e' netta e non ambigua: un segnale elettrofisiologico vale
# decine o migliaia di microvolt, cioe' millesimi di volt al massimo. Se la
# mediana dei valori assoluti supera questa soglia, il file e' in microvolt.
SOGLIA_RICONOSCIMENTO = 0.05


def trova_file(radice):
    return sorted(Path(radice).rglob("data_*.csv"))


def leggi(percorso):
    try:
        return pd.read_csv(percorso)
    except Exception as errore:
        return None


def riconosci_unita(percorsi):
    """Microvolt o volt? Si guarda l'ordine di grandezza."""
    campione = []
    for percorso in percorsi[:3]:
        frame = leggi(percorso)
        if frame is None:
            continue
        canali = [c for c in frame.columns if c.lower().startswith("channel")]
        if not canali:
            continue
        valori = frame[canali[0]].to_numpy(dtype=float)
        valori = valori[np.isfinite(valori)]
        if len(valori):
            campione.append(float(np.median(np.abs(valori))))
    if not campione:
        return None, 0.0
    tipico = float(np.median(campione))
    return ("microvolt" if tipico > SOGLIA_RICONOSCIMENTO else "volt"), tipico


def srotola(valori):
    """Toglie i giri dal contatore, che e' monotono per costruzione."""
    valori = np.asarray(valori, dtype=np.float64)
    if len(valori) < 2:
        return valori, 0
    salti = np.diff(valori) < 0
    giri = np.concatenate([[0], np.cumsum(salti)])
    return valori + giri * GIRO_MICROS_NS, int(salti.sum())


def esamina(percorsi):
    """Riepilogo di tutti i file, con i problemi trovati."""
    righe = []
    for percorso in percorsi:
        frame = leggi(percorso)
        if frame is None or len(frame) == 0:
            righe.append({"file": percorso.name, "righe": 0, "problema": "illeggibile"})
            continue

        voce = {"file": percorso.name, "percorso": percorso,
                "righe": len(frame), "colonne": list(frame.columns)}

        canali = [c for c in frame.columns if c.lower().startswith("channel")]
        voce["canali"] = canali
        if canali:
            valori = frame[canali[0]].to_numpy(dtype=float)
            valori = valori[np.isfinite(valori)]
            if len(valori):
                voce["media_uV"] = float(np.mean(valori))
                voce["dev_uV"] = float(np.std(valori))
                voce["min_uV"] = float(np.min(valori))
                voce["max_uV"] = float(np.max(valori))

        if "timestamp_ns" in frame.columns:
            grezzo = frame["timestamp_ns"].to_numpy(dtype=np.float64)
            _, giri = srotola(grezzo)
            voce["giri"] = giri
            voce["arco_grezzo_min"] = (grezzo.max() - grezzo.min()) / 1e9 / 60
            srotolato, _ = srotola(grezzo)
            voce["arco_vero_min"] = (srotolato.max() - srotolato.min()) / 1e9 / 60
            passi = np.diff(srotolato) / 1e9
            passi = passi[(passi > 0) & (passi < 10)]
            voce["passo_s"] = float(np.median(passi)) if len(passi) else None

        if "t" in frame.columns:
            t = frame["t"].to_numpy(dtype=np.float64)
            voce["arco_t_min"] = (t.max() - t.min()) / 60
            voce["t_iniziale"] = float(t.min())

        righe.append(voce)
    return righe


def ripara_tutto(percorsi, radice, destinazione, in_volt):
    """Ripara l'intera registrazione, non un file per volta.

    DUE COSE CHE VANNO FATTE INSIEME.

    IL TEMPO. Srotolare ogni file per conto suo non basta: ciascuno
    ripartirebbe dal proprio valore di micros, e gli otto file si
    sovrapporrebbero invece di concatenarsi. Il raccolto vedeva due ore
    invece di sette, e accostava campioni lontani fra loro.
    Qui si srotola DENTRO ogni file, poi si aggancia l'inizio di ogni file
    alla sua posizione vera usando l'orario del computer. Il contatore dello
    strumento da' il passo fine, l'orologio del computer la posizione
    grossolana: ciascuno fa la cosa che sa fare meglio.

    L'UNITA'. Il convertitore della stazione originale scriveva VOLT, e
    preprocess_recording li legge cosi'. Il registratore scrive microvolt:
    un fattore un milione, che faceva uscire gradini da centinaia di
    megavolt.
    """
    ordinati = sorted(percorsi, key=lambda p: (p.parent.name, p.name))
    riferimento = None
    riparati, note = 0, []

    for percorso in ordinati:
        frame = leggi(percorso)
        if frame is None or len(frame) == 0:
            continue

        if "t" not in frame.columns:
            note.append(f"{percorso.name}: manca la colonna t, saltato")
            continue
        t = frame["t"].to_numpy(dtype=np.float64)
        if riferimento is None:
            riferimento = float(t.min())
        scostamento = float(t.min()) - riferimento      # secondi dall'inizio

        if "timestamp_ns" in frame.columns:
            srotolato, giri = srotola(frame["timestamp_ns"].to_numpy(dtype=np.float64))
            srotolato -= srotolato.min()                # dal principio del file
            metodo = f"srotolato, {giri} giri" if giri else "monotono"
        else:
            srotolato = (t - t.min()) * 1e9
            metodo = "dalla colonna t"

        # si aggancia il file alla sua posizione nella registrazione
        frame["timestamp_ns"] = (srotolato + scostamento * 1e9).astype(np.int64)

        if in_volt:
            canali = [c for c in frame.columns if c.lower().startswith("channel")]
            for c in canali:
                frame[c] = frame[c].to_numpy(dtype=np.float64) / 1e6
            metodo += ", microvolt convertiti in volt"

        uscita = destinazione / percorso.relative_to(radice)
        uscita.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(uscita, index=False)
        riparati += 1
        note.append(f"{percorso.name}: {metodo}, inizio a +{scostamento/60:.1f} min")

    return riparati, note


def main():
    parser = argparse.ArgumentParser(
        description="Ispeziona e ripara una registrazione")
    parser.add_argument("--radice", default="raw_data")
    parser.add_argument("--ripara", action="store_true")
    parser.add_argument("--forza-conversione", choices=["si", "no"],
                        default=None,
                        help="forza o impedisce la conversione in volt; per "
                             "default l'unita' viene riconosciuta dai dati")
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    parser.add_argument("--destinazione", default=None,
                        help="dove scrivere i file riparati; per default "
                             "<radice>_riparato")
    args = parser.parse_args()

    radice = Path(args.radice)
    percorsi = trova_file(radice)
    if not percorsi:
        print(f"Nessun file data_*.csv sotto {radice.resolve()}")
        sys.exit(1)

    print("=" * 74)
    print("ISPEZIONE DELLA REGISTRAZIONE")
    print("=" * 74)
    print(f"  {len(percorsi)} file sotto {radice.resolve()}\n")

    unita, tipico = riconosci_unita(percorsi)
    voci = esamina(percorsi)
    utili = [v for v in voci if v.get("righe")]
    if not utili:
        print("  Nessun file leggibile.")
        sys.exit(1)

    # ---------------------------------------------------------------- forma
    print("[1/4] Forma dei file")
    if unita:
        print(f"      unita' riconosciuta: {unita.upper()} "
              f"(valore tipico {tipico:.6g})")
        if unita == "volt":
            print("      i file sono gia' nell'unita' attesa dagli script")
        else:
            print("      vanno convertiti in volt durante la riparazione")
    colonne = utili[0].get("colonne", [])
    print(f"      colonne: {colonne}")
    canali = utili[0].get("canali", [])
    print(f"      canali riconosciuti: {canali if canali else 'NESSUNO'}")
    if not canali:
        print("      >>> Nessuna colonna che inizi per 'channel': gli script")
        print("          di analisi non saprebbero quale usare.")

    totale = sum(v["righe"] for v in utili)
    print(f"      righe totali: {totale}")

    scrivi_riepilogo(args.json, {
        "script": "ispeziona",
        "radice": str(radice),
        "file": len(percorsi),
        "file_leggibili": len(utili),
        "righe": int(totale),
        "unita_riconosciuta": unita,
        "valore_tipico": float(tipico) if tipico is not None else None,
        "canali": canali,
    })

    # ------------------------------------------------------------- il tempo
    print(f"\n[2/4] L'asse dei tempi")
    giri_totali = sum(v.get("giri", 0) for v in utili)
    if giri_totali:
        print(f"      IL CONTATORE SI AZZERA: {giri_totali} giri in totale.")
        print(f"      micros() e' a 32 bit e torna a zero ogni 71.6 minuti.")
        print()
        print(f"      {'file':24s} {'righe':>7s} {'arco letto':>12s} "
              f"{'arco vero':>11s}")
        for v in utili:
            if "arco_grezzo_min" not in v:
                continue
            print(f"      {v['file']:24s} {v['righe']:7d} "
                  f"{v['arco_grezzo_min']:9.1f} min {v['arco_vero_min']:8.1f} min")
        arco_letto = sum(v.get("arco_grezzo_min", 0) for v in utili)
        arco_vero = sum(v.get("arco_vero_min", 0) for v in utili)
        print()
        print(f"      in totale gli script leggerebbero {arco_letto/60:.1f} ore")
        print(f"      invece delle {arco_vero/60:.1f} ore registrate davvero")
        print()
        print("      >>> I file vanno RIPARATI prima di qualunque analisi.")
        print("          Lanciare di nuovo con --ripara.")
    else:
        print("      il contatore non si azzera mai: l'asse dei tempi e' sano")
        passi = [v["passo_s"] for v in utili if v.get("passo_s")]
        if passi:
            passo = float(np.median(passi))
            print(f"      passo mediano {passo:.3f} s, "
                  f"cioe' {1/passo:.2f} campioni al secondo")

    archi = [v["arco_t_min"] for v in utili if "arco_t_min" in v]
    if archi:
        print(f"\n      secondo l'orario del computer: "
              f"{sum(archi)/60:.1f} ore in totale")

    # ------------------------------------------------------------ il segnale
    print(f"\n[3/4] Il segnale")
    con_segnale = [v for v in utili if "media_uV" in v]
    if not con_segnale:
        print("      nessun canale leggibile")
    else:
        print(f"      {'file':24s} {'media':>10s} {'dev':>9s} "
              f"{'minimo':>11s} {'massimo':>11s}")
        for v in con_segnale:
            print(f"      {v['file']:24s} {v['media_uV']:9.2f} "
                  f"{v['dev_uV']:8.2f} {v['min_uV']:10.1f} {v['max_uV']:10.1f}")
        tutte = np.concatenate([
            leggi(v["percorso"])[v["canali"][0]].to_numpy(dtype=float)
            for v in con_segnale])
        tutte = tutte[np.isfinite(tutte)]
        print()
        print(f"      sull'intera registrazione: media {np.mean(tutte):.2f} uV, "
              f"escursione {np.ptp(tutte):.1f} uV")
        print(f"      da {np.min(tutte):.1f} a {np.max(tutte):.1f} uV")

        # la deriva fra primo e ultimo file: con il carpoforo che si asciuga
        # e' l'informazione piu' interessante della registrazione
        if len(con_segnale) >= 2:
            primo, ultimo = con_segnale[0], con_segnale[-1]
            deriva = ultimo["media_uV"] - primo["media_uV"]
            print(f"      deriva dal primo all'ultimo file: {deriva:+.1f} uV")

    # ------------------------------------------------------------ riparazione
    print(f"\n[4/4] Riparazione")
    if not args.ripara:
        if giri_totali:
            print("      NON eseguita: rilanciare con --ripara")
        else:
            print("      non serve")
    else:
        destinazione = Path(args.destinazione or f"{radice}_riparato")
        if destinazione.exists():
            shutil.rmtree(destinazione)
        if args.forza_conversione is not None:
            converti = (args.forza_conversione == "si")
            print(f"      conversione forzata a '{args.forza_conversione}'")
        else:
            converti = (unita == "microvolt")
        riparati, note = ripara_tutto(percorsi, radice, destinazione, converti)
        for riga in note:
            print(f"      {riga}")
        print()
        print(f"      {riparati} file riscritti in {destinazione.resolve()}")
        if converti:
            print("      I canali sono stati convertiti in VOLT.")
        else:
            print("      I canali erano gia' in volt: non convertiti.")
        print()
        print("      Per le analisi:")
        print(f"         python diagnostics/segment_harvest.py "
              f"--refresh-cache --raw-root {destinazione}")

    print("\n" + "=" * 74)


if __name__ == "__main__":
    main()
