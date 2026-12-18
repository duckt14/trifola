# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""
================================================================================
diagnostics/eventi_rapidi.py
Gli eventi rapidi sono spike del fungo o artefatti del contatto?
================================================================================

PERCHE' LA DOMANDA SI RIAPRE. Nei nove mesi di registrazione i gradini avevano
ampiezza mediana di 2076 uV contro i circa 30 uV che Adamatzky riporta per
S. commune: settanta volte sopra. La conclusione fu che erano movimenti del
contatto elettrodo-tessuto, e con quei dati era giusta.

Con lo strumento nuovo la mediana e' 52.7 uV e tre eventi su quattro stanno
sotto i 100 uV. Lo stesso ordine di grandezza del segnale atteso. Quella
conclusione non regge piu' e va rifatta.

Non e' una questione accademica: il gating respinge i blocchi che contengono
troppi gradini, quindi se sono segnale sta buttando via proprio cio' che
cerchiamo.

--------------------------------------------------------------------------------
IL CRITERIO CHE DECIDE: LA DURATA
--------------------------------------------------------------------------------
Un artefatto di contatto e' un GRADINO: il potenziale salta e resta dov'e'
arrivato, perche' l'interfaccia fra metallo e tessuto si e' spostata. Dura un
campione.

Uno spike biologico e' un IMPULSO: sale, sta, e torna alla linea di base,
perche' il tessuto si depolarizza e si ripolarizza. Negli studi sui funghi
dura da minuti a decine di minuti.

A 4.2 campioni al secondo, un minuto sono 250 campioni. La differenza fra le
due cose e' quindi enorme e non richiede finezza: basta guardare se il
segnale torna indietro.

--------------------------------------------------------------------------------
TRE MISURE PER OGNI EVENTO
--------------------------------------------------------------------------------
  RITORNO       dopo il salto, il segnale torna verso il livello di prima
                oppure resta dov'e'? E' la misura decisiva.
  DURATA        quanto dura la deviazione dalla linea di base
  SIMMETRIA     un impulso biologico sale piu' in fretta di come scende;
                un artefatto non ha una forma

USO
    python diagnostics/eventi_rapidi.py --raw-root raw_data_riparato
    python diagnostics/eventi_rapidi.py --raw-root raw_data_riparato --soglia 20
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402


# Riferimento per S. commune. Serve a dire se un'ampiezza sia plausibile,
# non a decidere da sola.
AMPIEZZA_ATTESA_UV = 30.0

# Un evento e' un salto fra campioni consecutivi oltre questa soglia, in
# multipli della dispersione locale. Il valore non e' critico: si misura la
# forma degli eventi, non il loro numero.
SOGLIA_IN_SIGMA = 6.0

# Finestra attorno a ogni evento, in secondi. Deve contenere abbondantemente
# anche gli impulsi lunghi, altrimenti si misurerebbe la finestra invece
# dell'evento.
FINESTRA_PRIMA_S = 120.0
FINESTRA_DOPO_S = 600.0

# Un evento "torna" se dopo la finestra il livello e' risalito di almeno
# questa frazione del salto.
RITORNO_MINIMO = 0.5

# Rapporto minimo fra ampiezza dell'evento e rumore locale perche' l'evento
# sia classificabile.
#
# PERCHE' SERVE. Sul primo campione reale, dodici eventi su dodici avevano
# rapporti fra 0 e 4.1, mediana 2. Un evento che vale due volte il rumore
# locale non e' distinguibile dal rumore, e classificarlo come "torna" o
# "resta" produce numeri che sembrano misure e non lo sono: i valori di
# ritorno uscivano 207, -27, 5.7, cioe' divisioni per uno scostamento quasi
# nullo.
#
# Quattro volte e' il minimo per dire qualcosa. Sotto, l'evento si conta ma
# non si classifica.
RAPPORTO_MINIMO = 4.0


def _natura_del_rumore(scale, sigme):
    """Che tipo di rumore c'e' sotto, letto da come il sigma cala.

    La quantita' calcolata nella scansione - lo scarto fra le mediane di
    due finestre adiacenti - e' in sostanza la deviazione di Allan, e il
    modo in cui cala allargando la finestra dice da dove viene il rumore:

      sigma proporzionale a W^-0.5  -> rumore bianco, indipendente fra
                                       campioni: mediando se ne va. E' il
                                       rumore dell'elettronica.
      sigma costante                -> rumore flicker, 1/f: mediando NON
                                       se ne va. E' la firma di un processo
                                       con memoria: deriva di elettrodo,
                                       elettrochimica, o il vivente.
      sigma che cresce              -> cammino casuale, il segnale vaga.

    Serve a sapere che cosa limita la misura: se e' bianco, registrare piu'
    a lungo guadagna; se e' 1/f, non guadagna niente e il limite va
    attaccato dall'hardware o dagli elettrodi.
    """
    buone = np.isfinite(sigme) & (sigme > 0) & (scale > 0)
    if buone.sum() < 3:
        print("  (troppe poche scale per giudicare la natura del rumore)")
        return
    # pendenza in log-log: sigma ~ W^(-alfa)
    alfa = -float(np.polyfit(np.log(scale[buone]), np.log(sigme[buone]), 1)[0])
    print(f"  NATURA DEL RUMORE: il sigma cala come W^{-alfa:+.2f}")
    print(f"    (rumore bianco darebbe 0.50, rumore 1/f darebbe 0.00)")
    if alfa > 0.38:
        print("    -> prevale il rumore BIANCO dell'elettronica.")
        print("       Mediando se ne va: registrare piu' a lungo paga.")
    elif alfa > 0.15:
        print("    -> rumore MISTO, bianco sulle scale brevi e 1/f su")
        print("       quelle lunghe.")
    elif alfa > -0.15:
        print("    -> prevale il rumore FLICKER 1/f: mediando non se ne va.")
        print("       Non e' l'elettronica a limitare, e' qualcosa con")
        print("       memoria: elettrodi, elettrochimica, o il vivente.")
        print("       Da distinguere con una registrazione di controllo a")
        print("       ingresso cortocircuitato della stessa durata: se il")
        print("       corto da' lo stesso 1/f, viene dallo strumento.")
    else:
        print("    -> il segnale VAGA (cammino casuale): le fluttuazioni")
        print("       crescono allargando la finestra.")


def carica(radice):
    """Legge tutta la registrazione riparata in un'unica serie."""
    percorsi = sorted(Path(radice).rglob("data_*.csv"))
    if not percorsi:
        return None, None
    pezzi = []
    for percorso in percorsi:
        try:
            frame = pd.read_csv(percorso)
        except Exception:
            continue
        canali = [c for c in frame.columns if c.lower().startswith("channel")]
        if not canali or "timestamp_ns" not in frame.columns:
            continue
        pezzi.append(frame[["timestamp_ns"] + canali])
    if not pezzi:
        return None, None
    tutto = pd.concat(pezzi, ignore_index=True).sort_values("timestamp_ns")
    tempo = tutto["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    canali = [c for c in tutto.columns if c.lower().startswith("channel")]
    # i file riparati sono in volt: si lavora in microvolt, piu' leggibili
    segnale = tutto[canali].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    return tempo - tempo[0], segnale


def rileva_variazioni(segmento, passo, finestra_s=30.0, soglia_sigma=6.0):
    """Trova i cambi di livello, veloci O LENTI.

    PERCHE' NON BASTA GUARDARE LE DIFFERENZE FRA CAMPIONI CONSECUTIVI.
    Un artefatto di contatto e' un salto istantaneo, e si vede benissimo
    nella differenza fra due campioni. Uno spike biologico no: sale su
    decine di secondi, quindi fra un campione e il successivo cambia di
    frazioni di microvolt, sotto qualunque soglia.

    Verificato su un sintetico con trenta impulsi di forma nota: il
    rilevatore sulle differenze consecutive ne trovava ZERO. Cercava solo
    cio' che e' veloce, e dichiarava che non c'era altro.

    E' esattamente il difetto del rilevatore di gradini del raccolto, che
    percio' non puo' aver mai visto uno spike anche se c'era.

    Qui si confrontano le mediane di due finestre adiacenti: cosi' un
    cambiamento viene visto sia che avvenga in un campione sia che impieghi
    mezzo minuto.
    """
    larghezza = max(3, int(finestra_s / passo))
    n = len(segmento)
    if n < 4 * larghezza:
        return np.array([]), np.array([])

    # mediane scorrevoli prima e dopo ogni punto
    serie = pd.Series(segmento)
    prima = serie.rolling(larghezza, min_periods=larghezza//2).median().to_numpy()
    dopo = serie[::-1].rolling(larghezza, min_periods=larghezza//2).median().to_numpy()[::-1]
    variazione = np.full(n, np.nan)
    variazione[:-larghezza] = dopo[larghezza:] - prima[:-larghezza]

    # LA DERIVA LENTA VA TOLTA PRIMA DI MISURARE LA DISPERSIONE.
    # La variazione fra due finestre adiacenti contiene due cose: gli eventi
    # e la deriva. Quanto piu' le finestre sono larghe, tanto piu' pesa la
    # deriva: con 60 uV di deriva su 8.5 ore, due finestre da 300 s distano
    # di per se' 7 uV, e sei sigma diventano 47 uV. Verificato su un
    # sintetico con trenta impulsi noti da 20 uV: senza questa correzione il
    # rilevatore a 300 s ne trovava ZERO, perche' la deriva stessa aveva
    # alzato l'asticella sopra gli impulsi.
    #
    # Si sottrae percio' alla variazione la sua mediana scorrevole su una
    # scala molto piu' lunga (venti finestre): la deriva, che su quella
    # scala e' quasi costante, se ne va; un evento isolato, che occupa una
    # frazione minima di quella scala, resta.
    serie_var = pd.Series(variazione)
    lento = max(21, 20 * larghezza)
    fondo = serie_var.rolling(lento, center=True, min_periods=larghezza
                              ).median().to_numpy()
    residuo = variazione - np.where(np.isfinite(fondo), fondo, 0.0)

    # LA DISPERSIONE VA STIMATA SULLA PARTE PIU' QUIETA, NON SULLA MEDIANA.
    # La mediana assoluta regge fino a che gli eventi occupano meno di meta'
    # della registrazione, ma si gonfia molto prima. Nel sintetico con
    # trenta impulsi, a finestre di 120 s gli impulsi coprono un terzo dei
    # campioni e bastavano a portare la soglia a 20 uV, cioe' sopra gli
    # impulsi stessi da 20 uV: zero rilevati.
    #
    # Si prende percio' il primo quartile di |residuo|, che per una
    # gaussiana vale 0.3186 sigma: regge fino a tre quarti di campioni
    # contaminati, e misura il rumore dei tratti in cui non succede nulla.
    valide = residuo[np.isfinite(residuo)]
    if len(valide) < 50:
        return np.array([]), np.array([])
    scarti = np.abs(valide - np.median(valide))
    dispersione = float(np.quantile(scarti, 0.25)) / 0.3186
    if dispersione <= 0:
        # succede se un quarto dei campioni e' identico: si ripiega sulla
        # mediana, meno robusta ma mai nulla
        dispersione = 1.4826 * float(np.median(scarti))
    if dispersione <= 0:
        return np.array([]), np.array([])

    return residuo, np.full(n, soglia_sigma * dispersione)


def trova_eventi(tempo, segnale, soglia_sigma, finestra_s=30.0):
    """Istanti in cui il livello cambia, in modo veloce o graduale.

    Restituisce (indici, soglia_in_microvolt). La soglia va restituita e
    stampata: da sola, "un evento oltre sei sigma" non dice niente, perche'
    sei sigma possono valere mezzo microvolt o cinquanta, e la differenza
    decide se il risultato e' "il fungo e' silenzioso" oppure "il
    rilevatore e' cieco".
    """
    passo = float(np.median(np.diff(tempo)))
    variazione, soglia = rileva_variazioni(segnale, passo,
                                           finestra_s=finestra_s,
                                           soglia_sigma=soglia_sigma)
    if len(variazione) == 0:
        return [], float("nan")
    soglia_uv = float(soglia[0])

    sopra = np.abs(variazione) > soglia
    indici = np.flatnonzero(sopra & np.isfinite(variazione))
    if len(indici) == 0:
        return [], soglia_uv

    # un cambiamento graduale accende molti campioni di fila: si tiene il
    # punto di variazione massima di ogni gruppo, non tutti
    gruppi, corrente = [], [indici[0]]
    separazione = max(3, int(60.0 / passo))
    for i in indici[1:]:
        if i - corrente[-1] <= separazione:
            corrente.append(i)
        else:
            gruppi.append(corrente)
            corrente = [i]
    gruppi.append(corrente)

    indici = [int(g[int(np.argmax(np.abs(variazione[g])))]) for g in gruppi]
    return indici, soglia_uv


def misura_evento(tempo, segnale, indice, passo):
    """Le misure che decidono la natura dell'evento.

    LA LINEA DI BASE VA ESTRAPOLATA, NON PRESA FISSA.
    La registrazione del carpoforo che si asciuga deriva di circa 500 uV
    all'ora, cioe' 80 uV nei dieci minuti della finestra: dello stesso
    ordine degli eventi che si vogliono misurare. Confrontando con un
    livello fisso, ogni evento sembrerebbe "non tornare" solo perche' il
    segnale sta scivolando per conto suo.

    Si adatta quindi una retta sulla finestra PRIMA dell'evento e la si
    prolunga dopo: il ritorno si misura rispetto a dove il segnale sarebbe
    arrivato senza l'evento.
    """
    prima = int(FINESTRA_PRIMA_S / passo)
    dopo = int(FINESTRA_DOPO_S / passo)
    inizio = max(0, indice - prima)
    fine = min(len(segnale), indice + dopo)
    if indice - inizio < 20 or fine - indice < 20:
        return None

    t_prima = tempo[inizio:indice]
    y_prima = segnale[inizio:indice]
    buoni = np.isfinite(y_prima)
    if buoni.sum() < 10:
        return None

    # tendenza locale, prolungata oltre l'evento
    pendenza, intercetta = np.polyfit(t_prima[buoni], y_prima[buoni], 1)
    def atteso(t):
        return pendenza * t + intercetta

    residuo_prima = y_prima[buoni] - atteso(t_prima[buoni])
    rumore = 1.4826 * np.median(np.abs(residuo_prima - np.median(residuo_prima)))
    if rumore <= 0:
        rumore = float(np.std(residuo_prima)) or 1e-9

    t_dopo = tempo[indice + 1:fine]
    y_dopo = segnale[indice + 1:fine] - atteso(t_dopo)     # senza la deriva
    if len(y_dopo) < 10:
        return None

    larghezza = max(3, int(20.0 / passo))
    subito = float(np.median(y_dopo[:larghezza]))
    alla_fine = float(np.median(y_dopo[-larghezza:]))
    # il ritorno ha senso solo se lo scostamento iniziale supera il rumore:
    # altrimenti si divide per un numero quasi nullo e il risultato esplode
    classificabile = abs(subito) >= RAPPORTO_MINIMO * rumore
    ritorno = (1.0 - alla_fine / subito) if classificabile else float("nan")

    # DURATA misurata contro il RUMORE, non contro meta' ampiezza.
    # Con rumore confrontabile all'evento, la soglia a meta' ampiezza viene
    # riattraversata subito e ogni evento sembra durare pochi secondi.
    soglia = 2.0 * rumore * np.sign(subito)
    oltre = (y_dopo > soglia) if subito > 0 else (y_dopo < soglia)
    # si tollera che il rumore scenda sotto soglia per brevi tratti
    tolleranza = max(2, int(10.0 / passo))
    durata, sotto = 0.0, 0
    for valore in oltre:
        if valore:
            durata += passo * (sotto + 1)
            sotto = 0
        else:
            sotto += 1
            if sotto > tolleranza:
                break

    return {"indice": int(indice),
            "istante_s": float(tempo[indice]),
            "ampiezza_uV": round(abs(subito), 2),
            "rumore_locale_uV": round(float(rumore), 2),
            "rapporto_su_rumore": round(abs(subito) / rumore, 1),
            "pendenza_uV_ora": round(float(pendenza) * 3600, 1),
            "ritorno": round(float(ritorno), 3) if classificabile else None,
            "durata_s": round(durata, 1),
            "classificabile": bool(classificabile),
            "torna": bool(ritorno >= RITORNO_MINIMO) if classificabile else None}


def salva(misure, args, quota):
    uscita = Path(args.out_root) / "_multiweek_results"
    uscita.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(misure).to_csv(uscita / "eventi_rapidi.csv", index=False)
    (uscita / "eventi_rapidi.json").write_text(json.dumps({
        "generato": datetime.now().isoformat(),
        "n_eventi": len(misure),
        "n_classificabili": sum(1 for m in misure if m["classificabile"]),
        "quota_ritorno": quota,
    }, indent=2))
    print(f"\n      dati in {uscita / 'eventi_rapidi.csv'}")
    # LA CARTELLA VA RESTITUITA, non lasciata chiusa qui dentro.
    # Il disegno, in fondo a main, la cercava fra le proprie variabili:
    # NameError, raccolto dal try che avvolge la chiamata, e il grafico
    # non veniva mai prodotto, in silenzio.
    return uscita


def main():
    parser = argparse.ArgumentParser(
        description="Spike del fungo o artefatti del contatto?")
    parser.add_argument("--raw-root", default="raw_data_riparato")
    parser.add_argument("--soglia", type=float, default=SOGLIA_IN_SIGMA)
    parser.add_argument("--salta-ore", type=float, default=0.0,
                        help="scarta le prime ore: l'inserimento degli "
                             "elettrodi produce un transitorio enorme")
    parser.add_argument("--finestra-s", type=float, default=30.0,
                        help="durata delle due finestre adiacenti di cui si "
                             "confrontano le mediane: e' la scala temporale "
                             "degli eventi che si cercano. 30 s trova i "
                             "cambiamenti di mezzo minuto, 300 s quelli di "
                             "qualche minuto")
    parser.add_argument("--scansione", action="store_true",
                        help="prova tutte le scale temporali e si ferma: "
                             "serve a scegliere --finestra-s invece di "
                             "indovinarla")
    parser.add_argument("--out-root", default="processed_data")
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    tempo, segnale = carica(args.raw_root)
    if tempo is None:
        print(f"Nessun dato leggibile sotto {args.raw_root}")
        sys.exit(1)

    if args.salta_ore > 0:
        dentro = tempo >= args.salta_ore * 3600
        tempo, segnale = tempo[dentro] - tempo[dentro][0], segnale[dentro]

    passo = float(np.median(np.diff(tempo)))
    print("=" * 74)
    print("GLI EVENTI RAPIDI: SPIKE O ARTEFATTI?")
    print("=" * 74)
    print(f"  {len(segnale)} campioni, {tempo[-1]/3600:.2f} ore, "
          f"passo {passo:.3f} s ({1/passo:.2f} Hz)")
    print(f"  segnale da {segnale.min():.1f} a {segnale.max():.1f} uV")

    if args.scansione:
        print()
        print("SCANSIONE DELLE SCALE TEMPORALI")
        print("  Il rilevatore e' accordato su una durata: confronta due")
        print("  finestre adiacenti, e vede bene solo gli eventi che durano")
        print("  come la finestra. Non sapendo quanto durino gli spike del")
        print("  carpoforo asciutto, si provano tutte le scale e si guarda")
        print("  dove compaiono.")
        print()
        print(f"  {'finestra':>10} {'sigma (uV)':>12} {'soglia (uV)':>12} "
              f"{'eventi':>8} {'all ora':>9}")
        scale, sigme, righe = [], [], []
        for f in (5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0, 600.0):
            if f / passo < 3 or len(segnale) < 4 * (f / passo):
                continue
            idx, sog = trova_eventi(tempo, segnale, args.soglia, finestra_s=f)
            if not np.isfinite(sog):
                continue
            scale.append(f)
            sigme.append(sog / args.soglia)
            righe.append({"finestra_s": float(f),
                          "sigma_uV": round(float(sog / args.soglia), 3),
                          "soglia_uV": round(float(sog), 2),
                          "eventi": int(len(idx)),
                          "eventi_ora": round(
                              len(idx) / (tempo[-1] / 3600), 1)})
            print(f"  {f:>8.0f} s {sog/args.soglia:>12.3f} {sog:>12.2f} "
                  f"{len(idx):>8d} {len(idx)/(tempo[-1]/3600):>9.1f}")
        print()
        _natura_del_rumore(np.array(scale), np.array(sigme))
        print()
        print("  Come si legge. Una scala e' credibile se il sigma resta")
        print("  piccolo rispetto al segnale atteso: dove il sigma cresce di")
        print("  colpo, la soglia e' fatta dalla deriva e non dal rumore, e")
        print("  gli zeri di quella riga non dicono niente. Scegliere la")
        print("  scala con piu' eventi fra quelle a sigma basso e rilanciare")
        print("  con --finestra-s.")

        # LA REGOLA DI SCELTA, SCRITTA INVECE CHE APPLICATA A OCCHIO.
        # «Piu' eventi fra le scale a sigma basso» e' la regola che
        # abbiamo usato a mano finora. Qui e' codificata: sono a sigma
        # basso le scale entro una volta e mezza il sigma minimo; fra
        # quelle vince chi trova piu' eventi. Resta un suggerimento, e
        # va letto accanto alla tabella: se la tabella non ha una zona
        # a sigma basso, nessuna scala e' credibile e il consiglio non
        # vale piu' della tabella da cui viene.
        consigliata, debole = None, False
        if righe:
            # QUALI SCALE SONO CREDIBILI: FINO AL MINIMO DEL SIGMA.
            # Mediando, il sigma cala finche' domina il rumore e
            # ricomincia a salire quando domina la deriva: il minimo e'
            # quel confine. Le scale fino al minimo misurano rumore, e
            # sono oneste; oltre, la soglia e' fatta dalla deriva e i
            # loro zeri non dicono niente.
            #
            # La prima versione prendeva invece le scale entro una volta
            # e mezza il sigma MINIMO. Su rumore bianco il sigma cala di
            # continuo, il minimo cade sulle finestre lunghe e quella
            # regola buttava via tutte le scale brevi - cioe' proprio
            # quelle dove gli impulsi si vedono. Su una prova con sette
            # impulsi iniettati non ne suggeriva nessuna.
            indice_minimo = min(range(len(righe)),
                                key=lambda i: righe[i]["sigma_uV"])
            buone = [r for r in righe[:indice_minimo + 1] if r["eventi"] > 0]
            print()
            if buone:
                scelta = max(buone, key=lambda r: r["eventi"])
                consigliata = scelta["finestra_s"]
                print(f"  Scala suggerita: --finestra-s {consigliata:.0f} "
                      f"({scelta['eventi']} eventi, sigma "
                      f"{scelta['sigma_uV']:.3f} uV; fra le scale fino al "
                      f"minimo del sigma, cioe' prima che domini la "
                      f"deriva).")

                # QUANDO IL SUGGERIMENTO NON E' UN RISULTATO.
                # Conteggi piccoli oscillano di loro: fra 6 e 3 eventi
                # la differenza sta dentro la fluttuazione di Poisson
                # (radice della somma), e «la scala con piu' eventi»
                # diventa «la scala che ha avuto fortuna». Vale la pena
                # dirlo, perche' un suggerimento numerico sembra sempre
                # piu' solido di quanto sia.
                altre = [r for r in buone if r is not scelta]
                secondo = max((r["eventi"] for r in altre), default=0)
                incerto = (scelta["eventi"] < 10
                           or abs(scelta["eventi"] - secondo)
                           <= (scelta["eventi"] + secondo) ** 0.5)
                if incerto:
                    debole = True
                    print()
                    print("  ATTENZIONE: il suggerimento e' debole. I "
                          "conteggi in gioco")
                    print(f"  sono troppo piccoli ({scelta['eventi']} "
                          f"contro {secondo}) perche' la differenza fra le")
                    print("  scale superi la propria fluttuazione: questa "
                          "scala non e'")
                    print("  dimostrata migliore delle altre credibili, "
                          "e' solo quella")
                    print("  che ha contato di piu'. Da trattare come un "
                          "punto di partenza,")
                    print("  non come una scelta fatta.")
            else:
                # NESSUN SUGGERIMENTO E' MEGLIO DI UNO VUOTO.
                # Se nessuna scala a sigma basso trova eventi, indicarne
                # una lo stesso farebbe credere che la scelta sia fatta.
                print("  Nessuna scala fino al minimo del sigma trova "
                      "eventi: qui non")
                print("  c'e' una scala da suggerire. O il preparato tace "
                      "su tutte,")
                print("  o la soglia e' fatta dalla deriva; la colonna del "
                      "sigma dice")
                print("  quale dei due.")

        scrivi_riepilogo(args.json, {
            "script": "eventi_rapidi",
            "modo": "scansione",
            "radice": args.raw_root,
            "ore": round(float(tempo[-1] / 3600), 2),
            "scansione": righe,
            "finestra_consigliata_s": consigliata,
            "suggerimento_debole": bool(debole),
        })
        sys.exit(0)

    print(f"\n[1/4] Ricerca degli eventi (salti oltre {args.soglia:.0f} sigma "
          f"locali, su finestre di {args.finestra_s:.0f} s)")
    indici, soglia_uv = trova_eventi(tempo, segnale, args.soglia,
                                     finestra_s=args.finestra_s)
    if np.isfinite(soglia_uv):
        print(f"      la soglia vale {soglia_uv:.2f} uV "
              f"(un sigma = {soglia_uv/args.soglia:.2f} uV)")
    print(f"      {len(indici)} eventi, "
          f"{len(indici)/(tempo[-1]/3600):.1f} all'ora")
    if len(indici) < 5:
        print()
        print("      >>> TROPPO POCHI PER CONCLUDERE.")
        print(f"          Due letture possibili, e la soglia in microvolt "
              f"dice quale:")
        print(f"          - se {soglia_uv:.2f} uV e' molto meno del segnale "
              f"atteso (decine di uV),")
        print(f"            allora il rilevatore vedeva bene e il carpoforo "
              f"asciutto")
        print(f"            e' davvero quasi silenzioso su questa scala "
              f"temporale.")
        print(f"          - se e' dello stesso ordine, il rumore copre gli "
              f"eventi.")
        print(f"          Da provare: --finestra-s 300 (eventi di qualche "
              f"minuto invece")
        print(f"          che di mezzo minuto) e poi --soglia 4.")
        scrivi_riepilogo(args.json, {
            "script": "eventi_rapidi", "modo": "ricerca",
            "radice": args.raw_root, "finestra_s": args.finestra_s,
            "soglia_uV": round(float(soglia_uv), 2)
                         if np.isfinite(soglia_uv) else None,
            "eventi": int(len(indici)), "concluso": False,
            "motivo": "troppo pochi eventi per concludere"})
        sys.exit(0)

    misure = [m for m in (misura_evento(tempo, segnale, i, passo)
                          for i in indici) if m]
    if len(misure) < 5:
        print("      troppo pochi eventi misurabili")
        scrivi_riepilogo(args.json, {
            "script": "eventi_rapidi", "modo": "ricerca",
            "radice": args.raw_root, "finestra_s": args.finestra_s,
            "soglia_uV": round(float(soglia_uv), 2)
                         if np.isfinite(soglia_uv) else None,
            "eventi": int(len(indici)), "misurabili": int(len(misure)),
            "concluso": False, "motivo": "troppo pochi eventi misurabili"})
        sys.exit(0)

    # ------------------------------------------------- IL CRITERIO --------
    print(f"\n[2/4] Quali eventi sono misurabili?")
    print(f"      un evento vale qualcosa solo se spicca almeno "
          f"{RAPPORTO_MINIMO:.0f} volte")
    print("      sul rumore locale: sotto, non si distingue dal rumore")
    rapporti = np.array([m["rapporto_su_rumore"] for m in misure])
    buoni = [m for m in misure if m["classificabile"]]
    print()
    print(f"      rapporto sul rumore: mediana {np.median(rapporti):.1f}x, "
          f"massimo {rapporti.max():.1f}x")
    print(f"      classificabili: {len(buoni)} su {len(misure)}")

    if len(buoni) < 5:
        print()
        print(f"      >>> TROPPO POCHI PER CONCLUDERE.")
        print(f"          Solo {len(buoni)} eventi superano {RAPPORTO_MINIMO:.0f} "
              f"volte il rumore locale.")
        print()
        pendenze = np.array([abs(m["pendenza_uV_ora"]) for m in misure])
        print(f"          La pendenza locale del segnale arriva a "
              f"{pendenze.max():.0f} uV/ora:")
        print("          il segnale ondeggia per conto suo molto piu' di")
        print("          quanto valgano gli eventi. Non c'e' una linea di")
        print("          base stabile contro cui misurarli.")
        print()
        print("          SERVE UNA REGISTRAZIONE DIVERSA: un periodo in cui")
        print("          il carpoforo sia equilibrato, per esempio una notte")
        print("          intera, invece di un transitorio di asciugamento.")
        salva(misure, args, None)
        scrivi_riepilogo(args.json, {
            "script": "eventi_rapidi", "modo": "ricerca",
            "radice": args.raw_root, "finestra_s": args.finestra_s,
            "soglia_uV": round(float(soglia_uv), 2)
                         if np.isfinite(soglia_uv) else None,
            "eventi": int(len(indici)), "misurabili": int(len(misure)),
            "classificabili": int(len(buoni)), "concluso": False,
            "motivo": "nessuna linea di base stabile contro cui misurare"})
        print("=" * 74)
        sys.exit(0)

    print(f"\n[3/5] Il segnale torna alla linea di base?")
    print("      e' la misura che separa un impulso biologico, che torna,")
    print("      da uno spostamento del contatto, che resta")
    tornano = [m for m in buoni if m["torna"]]
    restano = [m for m in buoni if not m["torna"]]
    print()
    print(f"      tornano alla base : {len(tornano):4d}  "
          f"({100*len(tornano)/len(buoni):.0f}%)")
    print(f"      restano spostati  : {len(restano):4d}  "
          f"({100*len(restano)/len(buoni):.0f}%)")

    # ------------------------------------------------- DURATA -------------
    print(f"\n[4/5] Quanto durano")
    for nome, gruppo in (("tornano", tornano), ("restano", restano)):
        if len(gruppo) < 3:
            continue
        durate = np.array([m["durata_s"] for m in gruppo])
        ampiezze = np.array([m["ampiezza_uV"] for m in gruppo])
        rapporti = np.array([m["rapporto_su_rumore"] for m in gruppo])
        print(f"      {nome}: durata mediana {np.median(durate):7.1f} s "
              f"({np.median(durate)/60:5.1f} min), "
              f"ampiezza {np.median(ampiezze):7.1f} uV, "
              f"{np.median(rapporti):.0f}x il rumore locale")

    # ------------------------------------------------- VERDETTO -----------
    print(f"\n[5/5] Verdetto")
    quota_ritorno = len(tornano) / len(buoni)
    durate_ritorno = (np.array([m["durata_s"] for m in tornano])
                      if tornano else np.array([]))
    ampiezze_ritorno = (np.array([m["ampiezza_uV"] for m in tornano])
                        if tornano else np.array([]))
    print()
    if quota_ritorno < 0.2:
        print("      >>> SONO ARTEFATTI DI CONTATTO.")
        print(f"          Solo il {100*quota_ritorno:.0f}% torna alla linea di")
        print("          base: gli altri sono spostamenti permanenti, cioe'")
        print("          il comportamento di un'interfaccia che si muove.")
        print("          Il gating fa bene a respingerli.")
    elif quota_ritorno > 0.6 and len(durate_ritorno):
        durata = float(np.median(durate_ritorno))
        ampiezza = float(np.median(ampiezze_ritorno))
        print(f"      >>> SONO IMPULSI, non gradini.")
        print(f"          Il {100*quota_ritorno:.0f}% torna alla linea di base,")
        print(f"          con durata mediana di {durata/60:.1f} minuti e")
        print(f"          ampiezza di {ampiezza:.0f} uV.")
        print()
        if durata > 30 and 5 < ampiezza < 2000:
            print(f"          Durata e ampiezza sono compatibili con quanto")
            print(f"          riportato per i funghi (riferimento per S.")
            print(f"          commune: circa {AMPIEZZA_ATTESA_UV:.0f} uV).")
            print()
            print("          IL GATING VA RIVISTO: respingere i blocchi che")
            print("          contengono questi eventi significa buttare via")
            print("          il segnale cercato.")
        else:
            print("          Ma durata o ampiezza sono fuori da quanto ci si")
            print("          aspetta da un impulso biologico: servono altre")
            print("          verifiche prima di chiamarli spike.")
    else:
        print(f"      >>> MISTI: il {100*quota_ritorno:.0f}% torna, il resto no.")
        print("          Probabilmente ci sono entrambe le cose, e vanno")
        print("          separate con il criterio del ritorno invece che con")
        print("          una soglia sull'ampiezza.")

    # ------------------------------------------------- SALVATAGGIO --------
    uscita = salva(misure, args, round(quota_ritorno, 3))

    scrivi_riepilogo(args.json, {
        "script": "eventi_rapidi",
        "modo": "ricerca",
        "radice": args.raw_root,
        "ore": round(float(tempo[-1] / 3600), 2),
        "finestra_s": args.finestra_s,
        "soglia_uV": round(float(soglia_uv), 2),
        "eventi": int(len(indici)),
        "misurabili": int(len(misure)),
        "classificabili": int(len(buoni)),
        "quota_ritorno": round(float(quota_ritorno), 3),
        "durata_mediana_s": (round(float(np.median(durate_ritorno)), 1)
                             if len(durate_ritorno) else None),
        "ampiezza_mediana_uV": (round(float(np.median(ampiezze_ritorno)), 1)
                                if len(ampiezze_ritorno) else None),
        "concluso": True,
    })

    try:
        disegna(tempo, segnale, misure, passo, uscita / "eventi_rapidi.png")
        print(f"\n      grafico: {uscita / 'eventi_rapidi.png'}")
        print("      (guardarlo: la forma degli eventi dice piu' di ogni")
        print("       statistica)")
    except Exception as errore:
        print(f"\n      grafico non generato ({errore})")

    print("=" * 74)


def disegna(tempo, segnale, misure, passo, percorso):
    fig = plt.figure(figsize=(12, 8))

    # la registrazione intera
    asse = fig.add_subplot(3, 1, 1)
    asse.plot(tempo / 3600, segnale, lw=0.3, color="#2B2A26")
    for m in misure:
        asse.axvline(m["istante_s"] / 3600,
                     color="tab:red" if m["torna"] else "tab:gray",
                     lw=0.5, alpha=0.5)
    asse.set_xlabel("ore")
    asse.set_ylabel("uV")
    asse.set_title("La registrazione, con gli eventi segnati "
                   "(rossi: tornano alla base)", fontsize=10, loc="left")

    # alcuni eventi da vicino
    tornano = [m for m in misure if m["torna"]][:2]
    restano = [m for m in misure if not m["torna"]][:2]
    posizione = 3          # i sottografici 1 e 2 sono la riga in alto
    for gruppo, titolo in ((tornano, "torna"), (restano, "resta")):
        for m in gruppo:
            if posizione > 6:
                break
            asse = fig.add_subplot(3, 2, posizione)
            posizione += 1
            i = m["indice"]
            prima = int(FINESTRA_PRIMA_S / passo)
            dopo = int(FINESTRA_DOPO_S / passo)
            a, b = max(0, i - prima), min(len(segnale), i + dopo)
            asse.plot((tempo[a:b] - tempo[i]) / 60, segnale[a:b],
                      lw=0.6, color="tab:red" if m["torna"] else "tab:gray")
            asse.axvline(0, color="k", lw=0.5, ls=":")
            asse.set_xlabel("minuti dall'evento", fontsize=8)
            asse.set_ylabel("uV", fontsize=8)
            asse.set_title(f"{titolo}: {m['ampiezza_uV']:.0f} uV, "
                           f"{m['durata_s']/60:.1f} min, "
                           f"{m['rapporto_su_rumore']:.0f}x rumore",
                           fontsize=8)
            asse.tick_params(labelsize=7)

    fig.tight_layout()
    fig.savefig(percorso, dpi=110)
    plt.close(fig)


if __name__ == "__main__":
    main()
