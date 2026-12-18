#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Le scintille: sono del fungo o dello strumento?

PERCHE' QUESTO SCRIPT ESISTE.
Le quattro figure prodotte finora concordano su un punto che nessuna
dichiarava:

  - la distribuzione delle variazioni su 30 s ha code molto piu' pesanti
    della gaussiana NEL CORTOCIRCUITO, piu' che nel carpoforo;
  - lo spettrogramma del cortocircuito ha un contrasto di 3.67x contro
    1.76x del carpoforo, cioe' il CONTROLLO risulta piu' strutturato del
    preparato;
  - nelle mappe di entrambi compaiono colonne rosse larghe su tutte le
    frequenze: una colonna a banda larga non e' un'oscillazione, e' un
    gradino o un impulso isolato;
  - la traccia del carpoforo tocca +95 e -85 uV in due istanti, contro
    un'escursione abituale di pochi microvolt.

Il controllo non puo' essere piu' strutturato del preparato. La
spiegazione che mette d'accordo tutto e' che entrambe le registrazioni
contengano impulsi rari, grandi e brevissimi - strumentali - e che nel
cortocircuito, dove non c'e' nient'altro, questi dominino la scena e
falsino ogni confronto.

LA DOMANDA DECISIVA, pero', e' un'altra. Se lo strumento da solo produce
impulsi da decine di microvolt, allora gli impulsi del carpoforo non si
possono attribuire al fungo senza prima contarli: va misurato se il
carpoforo ne ha PIU' di quanti ne faccia lo strumento per conto suo. Lo
strumento e' il proprio controllo, ed e' la prima volta che possiamo
porre la domanda in questi termini.

COSA FA
  [1] trova gli impulsi isolati in entrambe le registrazioni
  [2] ne confronta frequenza e ampiezza
  [3] dice se il carpoforo ne ha in eccesso, con un test sulle frequenze
  [4] prova di potenza su casi di natura nota
  Con --pulisci scrive una copia delle registrazioni senza gli impulsi,
  su cui rifare le altre figure.

Uso:
    python diagnostics/anomalie.py --raw-root raw_data \\
        --corto-root raw_data_corto --salta-ore 1
    python diagnostics/anomalie.py --raw-root raw_data \\
        --corto-root raw_data_corto --salta-ore 1 --pulisci
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figura_rumore import carica  # noqa: E402
from eventi_rapidi import rileva_variazioni  # noqa: E402
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402

# Un impulso e' tale se sporge dalla linea di base locale di almeno
# questo numero di dispersioni robuste. Otto e' alto di proposito: qui non
# si cercano eventi deboli, si cercano le anomalie che rovinano le
# statistiche di tutto il resto.
SOGLIA_SIGMA = 8.0

# La linea di base locale: mediana scorrevole su questa durata. Deve
# essere molto piu' lunga di un impulso e molto piu' corta della deriva.
BASE_S = 11.0

# Oltre questa durata non e' piu' un impulso strumentale: e' qualcosa che
# il segnale ha fatto. Due secondi, dieci campioni a 5 Hz.
DURATA_IMPULSO_S = 2.0

# Due superamenti piu' vicini di cosi' appartengono allo stesso impulso.
SEPARAZIONE_S = 3.0

# SERVONO DUE PASSATE, E DI DUE TIPI DIVERSI.
# Per gli impulsi brevi va bene il residuo rispetto a una mediana
# scorrevole. Per gli eventi lenti NO, e ho dovuto sbagliarlo due volte
# per vederlo: con una base di undici secondi un evento che sale in un
# minuto viene appiattito, e allargando la base a centoventi secondi la
# mediana comincia a SEGUIRE l'evento, quindi il residuo resta piccolo lo
# stesso. Verificato su un sintetico con venti eventi noti da 25 uV:
# zero trovati in entrambi i casi.
#
# Qualunque base scelga, un residuo rispetto alla propria mediana non
# puo' vedere cio' che dura quanto la base. Per gli eventi lenti si usa
# percio' il confronto fra le mediane di due finestre adiacenti, lo
# stesso rilevatore gia' validato in eventi_rapidi.py, che su quei trenta
# impulsi sintetici li trovava tutti e trenta.
FINESTRA_LENTA_S = 60.0


# ------------------------------------------------------------ RICERCA ----
# La dispersione locale si misura su questa durata. Dieci minuti: molto
# piu' di un impulso, molto meno di un episodio di deriva.
LOCALE_S = 600.0


def trova_impulsi(tempo, segnale, soglia_sigma=SOGLIA_SIGMA,
                  base_s=BASE_S, locale=False):
    """Impulsi isolati rispetto alla linea di base locale.

    La linea di base e' una mediana scorrevole, non una costante: la
    deriva lenta del preparato e' di decine di microvolt nelle dieci ore e
    sommergerebbe qualunque soglia fissa.

    La dispersione si misura sul residuo DOPO aver tolto la base, con la
    mediana assoluta: gli impulsi sono rari, quindi non la gonfiano.
    """
    passo = float(np.median(np.diff(tempo)))
    larghezza = max(3, int(base_s / passo))
    serie = pd.Series(segnale)
    base = serie.rolling(larghezza, center=True, min_periods=1).median()
    residuo = (serie - base).to_numpy()

    finiti = residuo[np.isfinite(residuo)]
    if len(finiti) < 100:
        return [], float("nan"), passo
    scala = 1.4826 * float(np.median(np.abs(finiti - np.median(finiti))))
    if scala <= 0:
        return [], float("nan"), passo

    # SOGLIA GLOBALE O LOCALE.
    # Con una soglia unica per tutta la registrazione, nei tratti in cui
    # la base si agita il residuo e' piu' grande e il rumore supera la
    # soglia da solo: il rilevatore trova piu' "impulsi" dove c'e' piu'
    # deriva, anche se non ce ne sono. Verificato su un sintetico con
    # sessanta impulsi iniettati in istanti qualunque dentro una deriva a
    # episodi: ne trovava 221, e risultavano associati alla deriva con
    # p = 0.0002. Un falso positivo netto.
    #
    # Questo conta per il confronto fra carpoforo e cotone, perche' il
    # cotone ha episodi di deriva violenti e il carpoforo no: una parte
    # dei suoi impulsi puo' essere solo questo.
    #
    # Con locale=True la soglia segue la dispersione dei dieci minuti
    # attorno a ogni punto, e la sensibilita' resta la stessa ovunque.
    if locale:
        largo = max(5, int(LOCALE_S / passo))
        scala_punto = 1.4826 * pd.Series(np.abs(residuo)).rolling(
            largo, center=True, min_periods=largo // 4).median().to_numpy()
        scala_punto[~np.isfinite(scala_punto) | (scala_punto <= 0)] = scala
        limite = soglia_sigma * scala_punto
        # si riporta la scala TIPICA effettivamente usata, non quella
        # globale: stampare la globale in modalita' locale direbbe una
        # soglia che il rilevatore non ha mai applicato
        scala = float(np.median(scala_punto))
    else:
        limite = soglia_sigma * scala

    sopra = np.flatnonzero(np.abs(residuo) > limite)
    if not len(sopra):
        return [], scala, passo

    separazione = max(2, int(SEPARAZIONE_S / passo))
    gruppi, corrente = [], [sopra[0]]
    for i in sopra[1:]:
        if i - corrente[-1] <= separazione:
            corrente.append(i)
        else:
            gruppi.append(corrente)
            corrente = [i]
    gruppi.append(corrente)

    impulsi = []
    for g in gruppi:
        picco = int(g[int(np.argmax(np.abs(residuo[g])))])
        ampiezza = float(residuo[picco])
        # durata: per quanti campioni il residuo resta oltre meta' picco
        meta = abs(ampiezza) / 2.0
        a = b = picco
        while a > 0 and abs(residuo[a - 1]) > meta:
            a -= 1
        while b < len(residuo) - 1 and abs(residuo[b + 1]) > meta:
            b += 1
        impulsi.append({
            "indice": picco,
            "ora": float(tempo[picco] / 3600.0),
            "ampiezza": ampiezza,
            "durata_s": (b - a + 1) * passo,
            "sigma": abs(ampiezza) / scala,
        })
    return impulsi, scala, passo


def _dettaglio(etichetta, eventi, scala, ore, metodo):
    print(f"    {etichetta}  ({metodo})")
    print(f"      dispersione del residuo: {scala*1000:.1f} nV")
    print(f"      soglia a {SOGLIA_SIGMA:.0f} sigma       : "
          f"{SOGLIA_SIGMA*scala:.2f} uV   <- sotto questa non si vede "
          f"niente")
    print(f"      trovati                : {len(eventi)} "
          f"({len(eventi)/ore:.2f} all'ora)")
    if not eventi:
        return
    ampiezze = np.array([abs(d["ampiezza"]) for d in eventi])
    durate = np.array([d["durata_s"] for d in eventi])
    print(f"      ampiezza               : mediana "
          f"{np.median(ampiezze):.2f} uV, massima {ampiezze.max():.1f} uV")
    print(f"      durata                 : mediana "
          f"{np.median(durate):.2f} s, massima {durate.max():.1f} s")
    for d in sorted(eventi, key=lambda d: -abs(d["ampiezza"]))[:4]:
        print(f"        ora {d['ora']:>5.2f}: {d['ampiezza']:+8.1f} uV, "
              f"{d['durata_s']:.1f} s, {d['sigma']:.0f} sigma")


def trova_eventi_lenti(tempo, segnale, soglia_sigma, finestra_s):
    """Eventi alla scala di un minuto, col rilevatore gia' validato.

    Confronta le mediane di due finestre adiacenti invece del residuo
    rispetto a una mediana: cosi' un cambiamento vale lo stesso che
    avvenga in un campione o in mezzo minuto.
    """
    passo = float(np.median(np.diff(tempo)))
    variazione, soglia = rileva_variazioni(segnale, passo,
                                           finestra_s=finestra_s,
                                           soglia_sigma=soglia_sigma)
    if not len(variazione):
        return [], float("nan")
    scala = float(soglia[0]) / soglia_sigma
    sopra = np.flatnonzero(np.abs(variazione) > soglia)
    if not len(sopra):
        return [], scala
    separazione = max(2, int(finestra_s / passo))
    gruppi, corrente = [], [sopra[0]]
    for i in sopra[1:]:
        if i - corrente[-1] <= separazione:
            corrente.append(i)
        else:
            gruppi.append(corrente)
            corrente = [i]
    gruppi.append(corrente)
    eventi = []
    for g in gruppi:
        picco = int(g[int(np.argmax(np.abs(variazione[g])))])
        eventi.append({
            "indice": picco,
            "ora": float(tempo[picco] / 3600.0),
            "ampiezza": float(variazione[picco]),
            "durata_s": (g[-1] - g[0] + 1) * passo,
            "sigma": abs(variazione[picco]) / scala,
        })
    return eventi, scala


def riassumi(nome, brevi, lunghi, scala_b, scala_l, ore, finestra_lenta):
    print(f"\n  {nome}  ({ore:.2f} h)")
    _dettaglio("impulsi brevi", brevi, scala_b, ore,
               f"residuo su mediana di {BASE_S:.0f} s")
    _dettaglio("eventi lenti", lunghi, scala_l, ore,
               f"finestre adiacenti di {finestra_lenta:.0f} s")


# ----------------------------------------------------------- CONFRONTO ---
def _ecc(conf):
    """L'eccesso in forma leggibile: con zero eventi di confronto il
    rapporto e' infinito, e stampare 'infx' sembra un errore."""
    e = conf["eccesso"]
    if not np.isfinite(e):
        return "solo carp."
    return f"{e:.2f}x"


def confronta_frequenze(n_a, ore_a, n_b, ore_b):
    """Il carpoforo ha piu' impulsi di quanti ne faccia lo strumento?

    Sotto l'ipotesi che la frequenza sia la stessa, il numero di impulsi
    che cadono nella registrazione A, dato il totale, segue una binomiale
    con probabilita' pari alla quota di tempo di A. E' il test esatto per
    due conteggi di Poisson con esposizioni diverse.
    """
    from scipy.stats import binomtest
    totale = n_a + n_b
    if totale == 0:
        return None
    quota = ore_a / (ore_a + ore_b)
    esito = binomtest(n_a, totale, quota, alternative="greater")
    attesi = totale * quota
    # L'ECCESSO E' IL RAPPORTO FRA LE FREQUENZE, non fra osservati e
    # attesi. Quest'ultimo e' sempre compresso verso uno, perche' gli
    # attesi contengono gia' meta' degli osservati: su un sintetico con
    # il triplo degli impulsi dava 1.52 invece di 3.
    freq_a = n_a / ore_a if ore_a > 0 else float("nan")
    freq_b = n_b / ore_b if ore_b > 0 else float("nan")
    return {"osservati": n_a, "attesi": float(attesi),
            "freq_a": freq_a, "freq_b": freq_b,
            "eccesso": freq_a / freq_b if freq_b > 0 else float("inf"),
            "p": float(esito.pvalue)}


def scala_comune(a, b, chiave):
    """Conteggi a parita' di ampiezza, non a parita' di sigma.

    IL CONFRONTO A SIGMA E' SBAGLIATO, E HA RIBALTATO UNA CONCLUSIONE.
    Ogni registrazione veniva analizzata con la soglia a otto volte il
    PROPRIO rumore. Ma il rumore del carpoforo e' venticinque volte
    quello dello strumento, quindi le due soglie erano 4.75 uV e 0.19 uV:
    due setacci con maglie completamente diverse.

    Il risultato: 20 impulsi nel carpoforo contro 219 nello strumento, e
    il verdetto "nessun eccesso, sono artefatti". Guardando le ampiezze,
    pero', i 219 dello strumento stanno tutti fra 0.2 e 0.6 uV, mentre i
    20 del carpoforo stanno fra 5 e 100 uV. Le due popolazioni non si
    sovrappongono nemmeno: sopra una soglia comune di 5 uV il carpoforo
    ne ha venti e lo strumento zero.

    Si contano percio' gli eventi sopra le stesse ampiezze in entrambe.
    """
    amp_a = np.array([abs(d["ampiezza"]) for d in a[chiave]])
    amp_b = np.array([abs(d["ampiezza"]) for d in b[chiave]])
    tutte = np.concatenate([amp_a, amp_b]) if (len(amp_a) or len(amp_b)) \
        else np.array([])
    if not len(tutte):
        return []
    # soglie a scalare, dalla piu' bassa che entrambe le passate potevano
    # vedere fino alla piu' alta osservata
    minima = max(a["soglie"][chiave], b["soglie"][chiave])
    massima = tutte.max()
    if not np.isfinite(minima) or minima <= 0 or massima <= minima:
        return []
    soglie = np.unique(np.round(
        np.logspace(np.log10(minima), np.log10(massima), 5), 2))
    righe = []
    for s in soglie:
        na = int(np.sum(amp_a >= s))
        nb = int(np.sum(amp_b >= s))
        righe.append((float(s), na, nb,
                      confronta_frequenze(na, a["ore"], nb, b["ore"])))
    return righe


def confronta_popolazioni(a, b, nome_b="strumento"):
    """Due popolazioni, e il confronto fatto a parita' di ampiezza."""
    print("\n" + "-" * 74)
    print(f"CARPOFORO CONTRO {nome_b.upper()}")
    print("-" * 74)
    print(f"  {'':<24} {'carpoforo':>12} {nome_b[:12]:>12}")
    print(f"  {'impulsi brevi':<24} {len(a['brevi']):>12} "
          f"{len(b['brevi']):>12}")
    print(f"  {'eventi lenti':<24} {len(a['lunghi']):>12} "
          f"{len(b['lunghi']):>12}")
    print(f"  {'ore':<24} {a['ore']:>12.2f} {b['ore']:>12.2f}")

    for etichetta, chiave in (("IMPULSI BREVI", "brevi"),
                              ("EVENTI LENTI", "lunghi")):
        ia, ib = a[chiave], b[chiave]
        print(f"\n  {etichetta}")
        if not ia and not ib:
            print("    nessun evento di questo tipo da nessuna delle due "
                  "parti")
            continue

        amp_a = np.array([abs(d["ampiezza"]) for d in ia])
        amp_b = np.array([abs(d["ampiezza"]) for d in ib])
        if len(amp_a):
            print(f"    carpoforo: {len(ia)} eventi, ampiezze da "
                  f"{amp_a.min():.2f} a {amp_a.max():.1f} uV "
                  f"(mediana {np.median(amp_a):.2f})")
        if len(amp_b):
            print(f"    {nome_b.lower():<9}: {len(ib)} eventi, ampiezze da "
                  f"{amp_b.min():.2f} a {amp_b.max():.1f} uV "
                  f"(mediana {np.median(amp_b):.2f})")
        if len(amp_a) and len(amp_b) and amp_a.min() > amp_b.max():
            print(f"    >>> LE DUE POPOLAZIONI NON SI SOVRAPPONGONO: il "
                  f"piu' piccolo")
            print(f"        evento del carpoforo ({amp_a.min():.2f} uV) e' "
                  f"{amp_a.min()/amp_b.max():.0f} volte il piu' grande")
            print(f"        di «{nome_b}» ({amp_b.max():.2f} uV). Non "
                  f"sono la stessa cosa.")

        righe = scala_comune(a, b, chiave)
        if righe:
            print()
            print(f"    A PARITA' DI AMPIEZZA (la frequenza e' per ora):")
            print(f"      {'sopra':>9} {'carpoforo':>11} "
                  f"{nome_b[:11]:>11} {'eccesso':>12} {'p':>9}")
            for s, na, nb, conf in righe:
                if conf is None:
                    continue
                print(f"      {s:>7.2f} uV {conf['freq_a']:>10.2f} "
                      f"{conf['freq_b']:>11.2f} {_ecc(conf):>12} "
                      f"{conf['p']:>9.5f}")
            decisiva = righe[0][3]
            if decisiva and decisiva["p"] < 0.01:
                print()
                print("    >>> ECCESSO REALE nel carpoforo, a parita' di "
                      "ampiezza.")
                if nome_b.lower().startswith("corto"):
                    print("        Non vengono dall'elettronica. Resta da "
                          "escludere il cavo")
                    print("        e l'interfaccia: il cortocircuito e' "
                          "fatto all'ingresso e")
                    print("        NON comprende i conduttori degli "
                          "elettrodi.")
                else:
                    print("        Questo controllo comprende i cavi e "
                          "l'interfaccia, quindi")
                    print("        l'eccesso non viene ne' "
                          "dall'elettronica ne' dal cavo.")
            elif decisiva:
                print()
                print("    >>> nessun eccesso a parita' di ampiezza: "
                      f"compatibili con")
                print(f"        quelli che «{nome_b}» produce da solo.")


# ------------------------------------------------------------ PULIZIA ----
def pulisci(radice, destinazione, soglia_sigma, salta_ore=0.0,
            soglia_uv=None):
    """Riscrive i file sostituendo gli impulsi con la linea di base.

    Non si cancellano i campioni: si cancellerebbe anche il tempo, e tutte
    le analisi che dipendono dal passo regolare andrebbero in crisi. Si
    sostituisce il valore con quello della mediana locale, che e' il
    valore che il segnale avrebbe avuto senza l'impulso.
    """
    percorsi = sorted(Path(radice).rglob("data_*.csv"))
    if not percorsi:
        print(f"    nessun file sotto {radice}")
        return 0
    tempo, segnale = carica(radice)
    if tempo is None:
        print(f"    {radice}: dati non leggibili")
        return 0
    impulsi, scala, passo = trova_impulsi(tempo, segnale, soglia_sigma)
    if not impulsi:
        print(f"    {radice}: nessun impulso, niente da pulire")
        return 0

    larghezza = max(3, int(BASE_S / passo))
    base = pd.Series(segnale).rolling(larghezza, center=True,
                                      min_periods=1).median().to_numpy()
    # SI SOSTITUISCE IL MINIMO INDISPENSABILE.
    # Allargare di tre secondi attorno a ogni picco toccava lo 0.47% dei
    # campioni per sostituirne una trentina davvero anomali: il resto era
    # segnale buono buttato via. Si prendono i campioni che superano la
    # soglia, allargati di due per raccogliere i fianchi dell'impulso.
    residuo = (pd.Series(segnale) - pd.Series(base)).to_numpy()
    # con --soglia-uv si toglie la stessa ampiezza da entrambe le
    # registrazioni, invece di un numero di sigma diverso per ciascuna
    limite = soglia_uv if soglia_uv else soglia_sigma * scala
    sopra = np.abs(residuo) > limite
    da_sostituire = sopra.copy()
    for k in (1, 2):
        da_sostituire[k:] |= sopra[:-k]
        da_sostituire[:-k] |= sopra[k:]

    ripulito = segnale.copy()
    ripulito[da_sostituire] = base[da_sostituire]

    radice_p = Path(radice)
    dest = Path(destinazione)
    scritti, consumati = 0, 0
    for percorso in percorsi:
        frame = pd.read_csv(percorso)
        canali = [c for c in frame.columns
                  if c.lower().startswith("channel")]
        n = len(frame)
        pezzo = ripulito[consumati:consumati + n]
        consumati += n
        if len(pezzo) != n:
            continue
        for c in canali:
            frame[c] = pezzo / 1e6          # si torna ai volt
        fuori = dest / percorso.relative_to(radice_p)
        fuori.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(fuori, index=False)
        scritti += 1
    print(f"    {radice}: {int(da_sostituire.sum())} campioni sostituiti "
          f"({100*da_sostituire.mean():.3f}%), {scritti} file in {dest}")
    return scritti


# ------------------------------------------------------------ POTENZA ----
def prova_di_potenza():
    """Il confronto distingue casi di natura nota?"""
    print("=" * 74)
    print("PROVA DI POTENZA")
    print("=" * 74)
    print("  Tre coppie finte, con impulsi di natura nota. Lo script")
    print("  deve separare le due popolazioni e trovare l'eccesso dove")
    print("  c'e': fra i brevi nel caso B, fra i lunghi nel caso C.")
    print()

    fs = 4.99
    n = int(10 * 3600 * fs)
    t = np.arange(n) / fs

    def con_impulsi(rng, quanti, ampiezza=20.0, rumore=0.03):
        s = 100.0 + rng.normal(0, rumore, n)
        for i in rng.choice(np.arange(50, n - 50), quanti, replace=False):
            s[i] += ampiezza * rng.choice([-1, 1])
        return s

    casi = {
        "A  stessa frequenza": (40, 40, None,
                                "brevi: nessun eccesso; lunghi: nessuno"),
        "B  carpoforo 3 volte": (120, 40, None,
                                 "brevi: eccesso ~3x; lunghi: nessuno"),
        "C  30 eventi lenti nel carpoforo": (40, 40, "lenti",
                                             "brevi: nessun eccesso; "
                                             "lunghi: eccesso netto"),
    }

    for nome, (na, nb, extra, atteso) in casi.items():
        rng = np.random.default_rng(13)
        a = con_impulsi(rng, na)
        if extra == "lenti":
            for c in rng.choice(np.arange(1000, n - 9000), 30,
                                replace=False):
                d = np.arange(n) - c
                a += 25.0 * np.where(d < 0, 0,
                                     np.where(d < 300, d / 300.0,
                                              np.exp(-(d - 300) / 1500.0)))
        b = con_impulsi(rng, nb)
        ia, _, _ = trova_impulsi(t, a)
        ib, _, _ = trova_impulsi(t, b)
        print(f"  {nome}")
        print(f"      atteso : {atteso}")
        for tipo, sel in (("brevi", lambda d: d["durata_s"]
                           <= DURATA_IMPULSO_S),
                          ("lunghi", lambda d: d["durata_s"]
                           > DURATA_IMPULSO_S)):
            ga = [d for d in ia if sel(d)]
            gb = [d for d in ib if sel(d)]
            conf = confronta_frequenze(len(ga), 10.0, len(gb), 10.0)
            if conf is None:
                print(f"      {tipo:<7}: nessuno da nessuna delle due parti")
                continue
            print(f"      {tipo:<7}: {len(ga)} contro {len(gb)}, "
                  f"eccesso {_ecc(conf)}, p = {conf['p']:.4f}  "
                  f"-> {'ECCESSO' if conf['p'] < 0.01 else 'nessun eccesso'}")
        print()


# --------------------------------------------------------------- MAIN ----

def salta_elettrodi(args):
    """Quante ore scartare dalla registrazione con gli elettrodi.

    IL CONTROLLO VA TRATTATO COME IL CASO IN ESAME.
    La prima versione scartava un'ora dal carpoforo e zero dagli
    elettrodi, perche' avevo copiato il comportamento del
    cortocircuito. Ma il cortocircuito non ha elettrodi da far
    assestare, mentre la prova nel cotone si': inserirli produce lo
    stesso transitorio enorme, e lasciarlo dentro gonfia il conteggio
    degli impulsi del controllo proprio nelle prime ore. Un confronto
    fatto cosi' favorisce la conclusione "sono tutti artefatti" per
    costruzione.
    """
    scelto = getattr(args, "salta_ore_elettrodi", None)
    return args.salta_ore if scelto is None else scelto


def main():
    parser = argparse.ArgumentParser(
        description="Impulsi isolati: del fungo o dello strumento?")
    parser.add_argument("--raw-root", required=True)
    parser.add_argument("--corto-root", default=None)
    parser.add_argument("--salta-ore", type=float, default=0.0)
    parser.add_argument("--soglia", type=float, default=SOGLIA_SIGMA)
    parser.add_argument("--finestra-lenta", type=float,
                        default=FINESTRA_LENTA_S,
                        help="scala temporale della seconda passata, "
                             "quella che cerca gli eventi del preparato")
    parser.add_argument("--elettrodi-root", default=None,
                        help="registrazione con gli elettrodi collegati e "
                             "uniti alle punte in un substrato non vivo: "
                             "e' il controllo che comprende anche i cavi")
    parser.add_argument("--salta-ore-elettrodi", type=float, default=None,
                        help="ore da scartare in testa alla registrazione "
                             "con gli elettrodi. Per difetto le stesse "
                             "del carpoforo: anche li' gli elettrodi sono "
                             "appena stati inseriti e hanno lo stesso "
                             "transitorio di assestamento. Il "
                             "cortocircuito invece non ne ha, perche' non "
                             "ha elettrodi")
    parser.add_argument("--soglia-locale", action="store_true",
                        help="la soglia segue la dispersione dei dieci "
                             "minuti attorno a ogni punto, invece di "
                             "essere unica per tutta la registrazione. "
                             "Da usare quando una delle registrazioni ha "
                             "episodi di deriva: con la soglia unica il "
                             "rumore la supera da solo proprio li', e si "
                             "contano impulsi che non esistono")
    parser.add_argument("--soglia-uv", type=float, default=None,
                        help="per la pulizia: toglie gli impulsi sopra "
                             "questa ampiezza in microvolt, la stessa "
                             "per entrambe le registrazioni, invece di "
                             "una soglia diversa per ciascuna")
    parser.add_argument("--pulisci", action="store_true",
                        help="scrive una copia senza impulsi, in "
                             "<radice>_pulito")
    parser.add_argument("--solo-potenza", action="store_true")
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    if args.solo_potenza:
        prova_di_potenza()
        return

    print("=" * 74)
    print("IMPULSI ISOLATI: DEL FUNGO O DELLO STRUMENTO?")
    print("=" * 74)
    print(f"  soglia {'LOCALE (dieci minuti)' if args.soglia_locale else 'globale (tutta la registrazione)'}")
    if not args.soglia_locale:
        print("  con --soglia-locale i conteggi cambiano: provale "
              "entrambe se una")
        print("  delle registrazioni ha episodi di deriva")

    risultati = {}

    def prendi(radice, nome, salta):
        tempo, segnale = carica(radice)
        if tempo is None:
            print(f"  {nome}: dati non leggibili sotto {radice}")
            return
        if salta > 0:
            dentro = tempo >= salta * 3600
            if int(dentro.sum()) > 1000:
                tempo = tempo[dentro] - tempo[dentro][0]
                segnale = segnale[dentro]
        # due passate, una per scala temporale
        brevi, scala_b, passo = trova_impulsi(tempo, segnale, args.soglia,
                                              base_s=BASE_S,
                                              locale=args.soglia_locale)
        lunghi, scala_l = trova_eventi_lenti(tempo, segnale, args.soglia,
                                             args.finestra_lenta)
        brevi = [d for d in brevi if d["durata_s"] <= DURATA_IMPULSO_S]
        ore = len(segnale) * passo / 3600.0
        riassumi(nome, brevi, lunghi, scala_b, scala_l, ore,
                 args.finestra_lenta)
        risultati[nome] = {"brevi": brevi, "lunghi": lunghi, "ore": ore,
                           "soglie": {"brevi": args.soglia * scala_b,
                                      "lunghi": args.soglia * scala_l}}

    prendi(args.raw_root, "Carpoforo", args.salta_ore)
    if args.corto_root:
        prendi(args.corto_root, "Cortocircuito", 0.0)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Elettrodi",
               salta_elettrodi(args))

    # I DUE CONTROLLI RISPONDONO A DOMANDE DIVERSE, quindi si fanno
    # entrambi i confronti invece di sceglierne uno:
    #   cortocircuito -> esclude l'elettronica, ma non i cavi
    #   elettrodi     -> esclude anche i cavi e l'interfaccia
    # Un eccesso che sopravvive al secondo e' del fungo; uno che sparisce
    # era del cavo.
    a = risultati.get("Carpoforo")
    for nome_c in ("Cortocircuito", "Elettrodi"):
        b = risultati.get(nome_c)
        if a and b:
            confronta_popolazioni(a, b, nome_c)

    # LA SOGLIA DEL CARPOFORO E' IL NUMERO CHE SERVE AL PASSO DOPO.
    # E' la soglia in microvolt da imporre uguale a tutte le
    # registrazioni con --soglia-uv: confrontare conteggi ottenuti a
    # soglie diverse e' l'errore che ci ha invertito una conclusione.
    def sintesi(voce):
        if not voce:
            return None
        ampiezze = [abs(d["ampiezza"]) for d in voce["brevi"]]
        return {
            "ore": round(float(voce["ore"]), 2),
            "impulsi_brevi": len(voce["brevi"]),
            "eventi_lenti": len(voce["lunghi"]),
            "soglia_brevi_uV": round(float(voce["soglie"]["brevi"]), 3),
            "soglia_lenti_uV": round(float(voce["soglie"]["lunghi"]), 3),
            "ampiezza_min_uV": round(min(ampiezze), 2) if ampiezze else None,
            "ampiezza_mediana_uV": (round(float(np.median(ampiezze)), 2)
                                    if ampiezze else None),
            "ampiezza_max_uV": round(max(ampiezze), 2) if ampiezze else None,
        }

    scrivi_riepilogo(args.json, {
        "script": "anomalie",
        "soglia_locale": bool(args.soglia_locale),
        "soglia_sigma": args.soglia,
        "soglia_uv_imposta": args.soglia_uv,
        "registrazioni": {nome: sintesi(voce)
                          for nome, voce in risultati.items()},
        "soglia_comune_suggerita_uV": (
            round(float(a["soglie"]["brevi"]), 2) if a else None),
    })

    if args.pulisci:
        print("\n" + "-" * 74)
        print("PULIZIA")
        print("-" * 74)
        if args.soglia_uv:
            print(f"    soglia comune: {args.soglia_uv:.2f} uV su entrambe")
        pulisci(args.raw_root, f"{args.raw_root}_pulito", args.soglia,
                args.salta_ore, args.soglia_uv)
        if args.corto_root:
            pulisci(args.corto_root, f"{args.corto_root}_pulito",
                    args.soglia, 0.0, args.soglia_uv)
        print()
        print("  Rifare le figure sulle copie pulite, per esempio:")
        print(f"    python diagnostics/figura_spettrogramma.py \\")
        print(f"        --raw-root {args.raw_root}_pulito \\")
        print(f"        --corto-root {args.corto_root}_pulito "
              f"--salta-ore 1")

    print()
    prova_di_potenza()


if __name__ == "__main__":
    main()
