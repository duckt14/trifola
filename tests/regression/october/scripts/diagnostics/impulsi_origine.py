#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Gli impulsi del carpoforo e quelli del cotone sono la stessa cosa?

PERCHE' LA DOMANDA RESTA APERTA.
Il controllo con gli elettrodi nel cotone ha prodotto piu' impulsi del
carpoforo e piu' grandi, e il confronto a parita' di ampiezza dice
"nessun eccesso". Sembrerebbe chiuso. Non lo e', perche' quel controllo
NON E' ACCOPPIATO al caso in esame:

    deviazione del segnale   2.28 uV  contro  488.59 uV   (214x)
    dispersione a 60 s      534.5 nV  contro  37346 nV     (70x)
    pendenza di Allan         +0.11   contro    +0.76
    pendenza spettrale        -0.51   contro    -0.98

Non e' solo piu' rumoroso: ha una pendenza di Allan oltre quella del
cammino casuale, cioe' e' un processo di natura diversa, che deriva in
continuazione. Il criterio con cui avevo giudicato valido il controllo
guardava la dispersione a undici secondi, e quella coincide (1.1x) -
ma la mediana scorrevole a undici secondi e' un filtro passa-alto, e
nascondeva proprio la differenza.

Un contatto instabile produce impulsi mentre si muove. Quindi il cotone
dimostra che un'interfaccia BRUTTA genera impulsi di quelle dimensioni;
non dimostra che li generi l'interfaccia del carpoforo, che brutta non
e'. Per decidere servono caratteristiche che distinguano i due
meccanismi, non il solo conteggio.

I TRE TEST
  [1] Validita' del controllo: e' accoppiato, o e' un'altra cosa?
  [2] Polarita': gli impulsi hanno un verso preferito?
      Un contatto che si degrada produce impulsi quasi tutti dello
      stesso segno; un processo simmetrico no.
  [3] Associazione con la deriva: gli impulsi cadono nei momenti in cui
      la linea di base sta scorrendo in fretta?
      Se un impulso e' un sussulto del contatto, arriva quando il
      contatto si sta muovendo. E' il test che separa i due meccanismi.

Uso:
    python diagnostics/impulsi_origine.py --raw-root raw_data \\
        --elettrodi-root raw_data_elettrodi --salta-ore 1
    python diagnostics/impulsi_origine.py --solo-potenza
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figura_rumore import carica, curva_di_allan, pendenza  # noqa: E402
from anomalie import trova_impulsi, BASE_S  # noqa: E402
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402

# Finestra su cui si misura quanto la linea di base sta scorrendo attorno
# a un impulso. Cinque minuti per lato: abbastanza da misurare una deriva,
# abbastanza poco da restare "locale".
FINESTRA_DERIVA_S = 300.0

# L'impulso stesso va escluso dalla misura della deriva, altrimenti la
# deriva la crea lui.
ESCLUSIONE_S = 10.0

SORTEGGI = 4000


# ------------------------------------------------- [1] VALIDITA' --------
def caratterizza(tempo, segnale):
    curva = curva_di_allan(tempo, segnale)
    lunghe = {k: v for k, v in curva.items() if k >= 30}
    return {
        "deviazione": float(np.std(segnale - np.median(segnale))),
        "allan_11": curva.get(10.0, np.nan),
        "allan_60": curva.get(60.0, np.nan),
        "pendenza": -pendenza(lunghe) if len(lunghe) >= 3 else np.nan,
    }


def valuta_controllo(a, b, nome_b):
    """Il controllo e' accoppiato al caso in esame?

    Due criteri, dichiarati prima di guardare: il livello complessivo
    entro un fattore cinque, e la pendenza di Allan entro 0.3. Il primo
    dice che e' lo stesso ordine di fenomeno, il secondo che e' lo stesso
    TIPO di processo. Un controllo che fallisce il secondo non e' un
    controllo piu' severo: e' un'altra cosa.
    """
    print("\n" + "=" * 74)
    print(f"[1] IL CONTROLLO «{nome_b}» E' ACCOPPIATO?")
    print("=" * 74)
    print(f"  {'':<28} {'carpoforo':>12} {nome_b[:12]:>12} {'rapporto':>10}")
    for etichetta, chiave, unita in (
            ("deviazione del segnale (uV)", "deviazione", 1.0),
            ("dispersione a 10 s (nV)", "allan_11", 1000.0),
            ("dispersione a 60 s (nV)", "allan_60", 1000.0)):
        va, vb = a[chiave] * unita, b[chiave] * unita
        print(f"  {etichetta:<28} {va:>12.2f} {vb:>12.2f} "
              f"{vb/va:>9.1f}x")
    print(f"  {'pendenza di Allan':<28} {a['pendenza']:>+12.2f} "
          f"{b['pendenza']:>+12.2f} {b['pendenza']-a['pendenza']:>+9.2f}")

    livello = b["deviazione"] / a["deviazione"]
    differenza = abs(b["pendenza"] - a["pendenza"])
    print()
    ok_livello = 0.2 <= livello <= 5.0
    ok_tipo = differenza <= 0.3
    print(f"  livello entro un fattore 5 : "
          f"{'si' if ok_livello else 'NO'}  ({livello:.1f}x)")
    print(f"  stessa natura del rumore   : "
          f"{'si' if ok_tipo else 'NO'}  (differenza {differenza:.2f})")
    print()
    if ok_livello and ok_tipo:
        print("  >>> CONTROLLO ACCOPPIATO: i conteggi si possono "
              "confrontare.")
    else:
        print("  >>> CONTROLLO NON ACCOPPIATO.")
        print("      Dimostra che un'interfaccia di QUEL tipo produce")
        print("      impulsi; non che li produca quella del carpoforo.")
        print("      I conteggi a confronto non decidono: servono i test")
        print("      [2] e [3], che guardano la natura degli impulsi e non")
        print("      il loro numero.")
    return ok_livello and ok_tipo


# ------------------------------------------------- [2] POLARITA' --------
def test_polarita(nome, impulsi):
    from scipy.stats import binomtest
    if len(impulsi) < 8:
        print(f"  {nome:<14}: {len(impulsi)} impulsi, troppo pochi")
        return None
    positivi = sum(1 for d in impulsi if d["ampiezza"] > 0)
    esito = binomtest(positivi, len(impulsi), 0.5)
    quota = positivi / len(impulsi)
    print(f"  {nome:<14}: {positivi} positivi su {len(impulsi)} "
          f"({100*quota:.0f}%), p = {esito.pvalue:.5f}"
          f"{'   <- verso preferito' if esito.pvalue < 0.01 else ''}")
    return {"quota": quota, "p": float(esito.pvalue)}


def confronta_polarita(nome_a, ia, nome_b, ib, banda=None):
    """La domanda vera: le DUE popolazioni hanno lo stesso verso?

    IL CONFRONTO CONTRO IL 50% NON BASTA.
    La prima versione misurava, per ogni registrazione separatamente, se
    la quota di positivi si scostasse dalla meta'. Sui dati veri dava
    carpoforo 72% con p=0.10 (non significativo, diciotto eventi) ed
    elettrodi 13% con p<1e-5. Letta cosi' sembra che solo una delle due
    abbia un verso. Ma la domanda non era quella: era se le due
    popolazioni siano la stessa cosa, e il confronto diretto fra 13/18 e
    23/182 da' p = 1.2e-07. Era il test che mancava.
    """
    from scipy.stats import fisher_exact
    if banda is not None:
        lo, hi = banda
        ia = [d for d in ia if lo <= abs(d["ampiezza"]) <= hi]
        ib = [d for d in ib if lo <= abs(d["ampiezza"]) <= hi]
    if len(ia) < 5 or len(ib) < 5:
        print(f"    troppo pochi eventi ({len(ia)} e {len(ib)})")
        return None
    pa = sum(1 for d in ia if d["ampiezza"] > 0)
    pb = sum(1 for d in ib if d["ampiezza"] > 0)
    _, p = fisher_exact([[pa, len(ia) - pa], [pb, len(ib) - pb]])
    print(f"    {nome_a}: {pa}/{len(ia)} positivi ({100*pa/len(ia):.0f}%)"
          f"   {nome_b}: {pb}/{len(ib)} positivi ({100*pb/len(ib):.0f}%)")
    print(f"    differenza fra le due: p = {p:.3e}"
          f"{'   <- popolazioni diverse' if p < 0.01 else ''}")
    return {"p": float(p)}


def banda_comune(ia, ib, quota=0.8):
    """L'intervallo di ampiezza in cui vivono entrambe le popolazioni.

    SERVE PERCHE' POLARITA' E DURATA POSSONO DIPENDERE DALL'AMPIEZZA.
    Gli impulsi del cotone sono piu' grandi di quelli del carpoforo
    (mediana 20.2 contro 11.1 uV). Se il verso o la durata cambiassero
    con l'ampiezza, una differenza fra le due popolazioni potrebbe
    essere solo questo. Confrontandole dentro la stessa fascia di
    ampiezza, quella possibilita' e' esclusa.
    """
    aa = np.array([abs(d["ampiezza"]) for d in ia])
    ab = np.array([abs(d["ampiezza"]) for d in ib])
    if not len(aa) or not len(ab):
        return None
    lo = max(aa.min(), ab.min())
    hi = min(np.quantile(aa, quota), np.quantile(ab, quota))
    return (lo, hi) if hi > lo else None


# --------------------------------------------- [3] DERIVA LOCALE -------
def deriva_locale(tempo, base, indici, passo):
    """Quanto la linea di base scorre attorno a ciascun istante, in uV/h.

    Si confrontano le mediane dei due tratti ai lati dell'istante,
    saltando i secondi immediatamente attorno perche' li' c'e' l'impulso
    e sarebbe lui a creare la deriva che vogliamo misurare.
    """
    larghezza = int(FINESTRA_DERIVA_S / passo)
    buco = int(ESCLUSIONE_S / passo)
    fuori = []
    for i in indici:
        a0, a1 = i - larghezza - buco, i - buco
        b0, b1 = i + buco, i + larghezza + buco
        if a0 < 0 or b1 >= len(base):
            continue
        prima = np.median(base[a0:a1])
        dopo = np.median(base[b0:b1])
        ore = (FINESTRA_DERIVA_S + ESCLUSIONE_S) / 3600.0
        fuori.append(abs(dopo - prima) / ore)
    return np.array(fuori)


def test_deriva(nome, tempo, segnale, impulsi, seme=0):
    """Gli impulsi cadono dove la linea di base sta scorrendo?

    Nullo: gli impulsi cadono in istanti qualunque della registrazione.
    Si sorteggiano altrettanti istanti e si confronta la deriva mediana.
    """
    if len(impulsi) < 8:
        print(f"  {nome:<14}: troppo pochi impulsi")
        return None
    passo = float(np.median(np.diff(tempo)))
    larghezza = max(3, int(BASE_S / passo))
    base = pd.Series(segnale).rolling(larghezza, center=True,
                                      min_periods=1).median().to_numpy()

    indici = [d["indice"] for d in impulsi]
    vera = deriva_locale(tempo, base, indici, passo)
    if len(vera) < 5:
        print(f"  {nome:<14}: impulsi troppo vicini ai bordi")
        return None
    osservata = float(np.median(vera))

    rng = np.random.default_rng(seme)
    margine = int((FINESTRA_DERIVA_S + ESCLUSIONE_S) / passo) + 1
    possibili = np.arange(margine, len(segnale) - margine)
    finte = np.empty(SORTEGGI)
    for k in range(SORTEGGI):
        scelti = rng.choice(possibili, size=len(vera), replace=False)
        d = deriva_locale(tempo, base, scelti, passo)
        finte[k] = float(np.median(d)) if len(d) else np.nan
    finte = finte[np.isfinite(finte)]
    if not len(finte):
        return None
    p = float((np.sum(finte >= osservata) + 1) / (len(finte) + 1))
    attesa = float(np.median(finte))
    # UNA DERIVA TRASCURABILE NON PUO' SPIEGARE NIENTE.
    # Nel cortocircuito la base si muove di frazioni di nanovolt l'ora, e
    # il test dava p=0.00025 su un rapporto fra due numeri praticamente
    # nulli. Significativo e irrilevante sono cose diverse: sotto un
    # microvolt l'ora non c'e' nessuna deriva da seguire.
    if attesa < 1.0:
        print(f"  {nome:<14}: deriva trascurabile "
              f"({attesa:.3f} uV/h): test non applicabile")
        return None
    print(f"  {nome:<14}: deriva agli impulsi {osservata:.1f} uV/h, "
          f"in istanti qualunque {attesa:.1f} uV/h "
          f"({osservata/attesa:.1f}x), p = {p:.5f}"
          f"{'   <- associati alla deriva' if p < 0.01 else ''}")
    return {"osservata": osservata, "attesa": attesa,
            "rapporto": osservata / attesa if attesa else np.nan, "p": p}


# ------------------------------------------------------- DURATA --------
def test_durata(a, b, nome_a, nome_b):
    from scipy.stats import mannwhitneyu
    da = np.array([d["durata_s"] for d in a])
    db = np.array([d["durata_s"] for d in b])
    if len(da) < 8 or len(db) < 8:
        print("  troppo pochi impulsi per confrontare le durate")
        return None
    esito = mannwhitneyu(da, db, alternative="two-sided")
    print(f"  durata mediana: {nome_a} {np.median(da):.2f} s, "
          f"{nome_b} {np.median(db):.2f} s, p = {esito.pvalue:.5f}"
          f"{'   <- distribuzioni diverse' if esito.pvalue < 0.01 else ''}")
    return {"p": float(esito.pvalue)}


# ------------------------------------------------------ POTENZA --------
def prova_di_potenza():
    """I test distinguono due meccanismi di natura nota?"""
    print("=" * 74)
    print("PROVA DI POTENZA")
    print("=" * 74)
    print("  Due registrazioni finte con lo stesso numero di impulsi, ma")
    print("  generati in due modi diversi. I conteggi non le distinguono;")
    print("  i test [2] e [3] devono farlo.")
    print()

    fs = 4.99
    n = int(10 * 3600 * fs)
    t = np.arange(n) / fs
    rng = np.random.default_rng(101)

    # UNA DERIVA CON EPISODI, non un cammino casuale puro.
    # Il primo sintetico che avevo scritto usava un cammino casuale
    # semplice e pesava gli impulsi sul suo gradiente istantaneo. Ma il
    # gradiente di un cammino casuale e' rumore bianco: non esistono
    # periodi "agitati" e periodi "calmi" sulla scala dei cinque minuti
    # su cui il test misura. Il test non trovava associazione, e aveva
    # ragione: nel sintetico non ce n'era. Un contatto che si degrada ha
    # invece proprio quegli episodi, quindi vanno costruiti.
    def liscia(x, secondi):
        larghezza = max(3, int(secondi * fs))
        return pd.Series(x).rolling(larghezza, center=True,
                                    min_periods=1).mean().to_numpy()

    agitazione = np.abs(liscia(rng.normal(0, 1, n), 1800.0))
    agitazione = agitazione / agitazione.mean()
    incrementi = rng.normal(0, 0.5, n) * agitazione
    deriva = np.cumsum(incrementi)
    deriva = deriva / np.std(deriva) * 400.0
    velocita = liscia(np.abs(incrementi), FINESTRA_DERIVA_S)

    casi = {}

    # A: contatto instabile - impulsi dove la deriva corre, tutti negativi
    s = 100.0 + deriva + rng.normal(0, 0.6, n)
    peso = velocita[:n - 100]
    peso = peso / peso.sum()
    dove = rng.choice(n - 100, size=60, replace=False, p=peso)
    for i in dove:
        s[i] -= abs(rng.normal(40, 15))
    casi["A contatto instabile"] = (s, "verso preferito, associati alla "
                                       "deriva")

    # B: processo indipendente - impulsi in istanti qualunque, segno misto
    s = 100.0 + deriva + rng.normal(0, 0.6, n)
    for i in rng.choice(np.arange(50, n - 50), 60, replace=False):
        s[i] += rng.normal(0, 40)
    casi["B indipendente"] = (s, "nessun verso, non associati")

    esiti = {}
    for nome, (segnale, atteso) in casi.items():
        print(f"  {nome}   (atteso: {atteso})")
        # soglia locale: con quella globale il rilevatore trovava
        # impulsi dove la base si agita, e il test si autoconfermava
        impulsi, _, _ = trova_impulsi(t, segnale, locale=True)
        brevi = [d for d in impulsi if d["durata_s"] <= 2.0]
        esiti[nome] = {
            "pol": test_polarita("    polarita'", brevi),
            "der": test_deriva("    deriva", t, segnale, brevi),
        }
        print()

    # IL CONFRONTO DIRETTO FRA DUE POPOLAZIONI: distingue versi opposti
    # da versi uguali, a parita' di ampiezza?
    print("  Confronto diretto fra due popolazioni di ampiezza simile:")
    base = 100.0 + rng.normal(0, 0.6, n)
    def con_verso(quota_positivi, quanti=120, seme=5):
        r = np.random.default_rng(seme)
        s = base.copy()
        eventi_attesi = []
        for i in r.choice(np.arange(50, n - 50), quanti, replace=False):
            segno = 1 if r.random() < quota_positivi else -1
            s[i] += segno * abs(r.normal(30, 8))
        return s
    prove = {
        "versi opposti (80% + contro 15% +)": (0.80, 0.15, "DEVE separare"),
        "stesso verso  (80% + contro 80% +)": (0.80, 0.80, "NON deve"),
    }
    for nome, (qa, qb, atteso) in prove.items():
        ia, _, _ = trova_impulsi(t, con_verso(qa, seme=5), locale=True)
        ib, _, _ = trova_impulsi(t, con_verso(qb, seme=6), locale=True)
        ia = [d for d in ia if d["durata_s"] <= 2.0]
        ib = [d for d in ib if d["durata_s"] <= 2.0]
        print(f"    {nome}  ({atteso})")
        banda = banda_comune(ia, ib)
        confronta_polarita("      A", ia, "B", ib, banda)
    print()

    # QUANTO VALGONO I DUE TEST, misurato qui e non affermato.
    a = esiti["A contatto instabile"]
    b = esiti["B indipendente"]
    print("  Esito della prova:")
    if a["pol"] and b["pol"]:
        bene = a["pol"]["p"] < 0.01 and b["pol"]["p"] >= 0.01
        print(f"    polarita' : {'DISTINGUE' if bene else 'non distingue'}"
              f"  (A p={a['pol']['p']:.5f}, B p={b['pol']['p']:.5f})")
    if a["der"] and b["der"]:
        bene = a["der"]["p"] < 0.01 and b["der"]["p"] >= 0.01
        print(f"    deriva    : {'DISTINGUE' if bene else 'NON DISTINGUE'}"
              f"  (A p={a['der']['p']:.5f}, B p={b['der']['p']:.5f})")
        if not bene:
            print("      La soglia locale, che serve a evitare i falsi")
            print("      positivi, normalizza via proprio cio' che questo")
            print("      test cerca. Un suo risultato POSITIVO conta; un")
            print("      risultato negativo non dimostra niente.")


# --------------------------------------------------------- MAIN --------
def main():
    parser = argparse.ArgumentParser(
        description="Gli impulsi hanno la stessa origine?")
    parser.add_argument("--raw-root", default=None)
    parser.add_argument("--elettrodi-root", default=None)
    parser.add_argument("--corto-root", default=None)
    parser.add_argument("--salta-ore", type=float, default=0.0)
    parser.add_argument("--solo-potenza", action="store_true")
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    if args.solo_potenza or not args.raw_root:
        prova_di_potenza()
        return

    dati, impulsi, profili = {}, {}, {}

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
        dati[nome] = (tempo, segnale)
        trovati, _, _ = trova_impulsi(tempo, segnale, locale=True)
        impulsi[nome] = [d for d in trovati if d["durata_s"] <= 2.0]
        profili[nome] = caratterizza(tempo, segnale)
        print(f"  {nome}: {tempo[-1]/3600:.2f} h, "
              f"{len(impulsi[nome])} impulsi brevi")

    print("=" * 74)
    print("ORIGINE DEGLI IMPULSI")
    print("=" * 74)
    prendi(args.raw_root, "Carpoforo", args.salta_ore)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Elettrodi", args.salta_ore)
    if args.corto_root:
        prendi(args.corto_root, "Cortocircuito", 0.0)
    if "Carpoforo" not in dati:
        sys.exit(1)

    accoppiati = {}
    for nome in ("Elettrodi", "Cortocircuito"):
        if nome in profili:
            accoppiati[nome] = bool(
                valuta_controllo(profili["Carpoforo"], profili[nome], nome))

    print("\n" + "=" * 74)
    print("[2] POLARITA': GLI IMPULSI HANNO UN VERSO PREFERITO?")
    print("=" * 74)
    print("  Un contatto che si degrada spinge quasi sempre nello stesso")
    print("  verso; un processo simmetrico no.")
    print()
    polarita = {}
    for nome in dati:
        polarita[nome] = test_polarita(nome, impulsi[nome])

    print("\n" + "=" * 74)
    print("[3] GLI IMPULSI CADONO DOVE LA BASE STA SCORRENDO?")
    print("=" * 74)
    print("  Se un impulso e' un sussulto del contatto, arriva quando il")
    print("  contatto si sta gia' muovendo.")
    print()
    esiti = {}
    for nome, (tempo, segnale) in dati.items():
        esiti[nome] = test_deriva(nome, tempo, segnale, impulsi[nome])

    if "Elettrodi" in impulsi:
        ic, ie = impulsi["Carpoforo"], impulsi["Elettrodi"]
        print("\n" + "=" * 74)
        print("[4] CARPOFORO CONTRO ELETTRODI, DIRETTAMENTE")
        print("=" * 74)
        print("  polarita', su tutti gli eventi:")
        pol_tutti = confronta_polarita("carpoforo", ic, "elettrodi", ie)
        banda = banda_comune(ic, ie)
        if banda:
            print()
            print(f"  polarita', solo fra {banda[0]:.1f} e {banda[1]:.1f} "
                  f"uV (dove vivono entrambe):")
            pol_banda = confronta_polarita("carpoforo", ic, "elettrodi",
                                           ie, banda)
        else:
            pol_banda = None
        print()
        print("  durata, su tutti gli eventi:")
        test_durata(ic, ie, "carpoforo", "elettrodi")
        if banda:
            lo, hi = banda
            print(f"  durata, solo fra {lo:.1f} e {hi:.1f} uV:")
            test_durata([d for d in ic if lo <= abs(d["ampiezza"]) <= hi],
                        [d for d in ie if lo <= abs(d["ampiezza"]) <= hi],
                        "carpoforo", "elettrodi")

    # ---- lettura d'insieme
    print("\n" + "=" * 74)
    print("LETTURA")
    print("=" * 74)
    if "Elettrodi" in impulsi:
        decisivo = pol_banda if pol_banda else pol_tutti
        if decisivo and decisivo["p"] < 0.01:
            print("  Gli impulsi del carpoforo e quelli del cotone hanno")
            print("  versi opposti, anche a parita' di ampiezza: sono due")
            print("  popolazioni diverse. Il cotone dimostra che "
                  "un'interfaccia")
            print("  instabile produce impulsi, ma non quelli del "
                  "carpoforo.")
        elif decisivo:
            print("  Polarita' e durata non separano le due popolazioni:")
            print("  gli impulsi del carpoforo restano compatibili con")
            print("  artefatti d'interfaccia.")
        print()

    c = esiti.get("Carpoforo")
    e = esiti.get("Elettrodi")
    if c and e:
        if e["p"] < 0.01 and c["p"] >= 0.01:
            print("  Gli impulsi degli elettrodi sono legati alla deriva, "
                  "quelli del")
            print("  carpoforo no. I due meccanismi sono diversi, e il "
                  "controllo nel")
            print("  cotone non spiega gli impulsi del carpoforo.")
        elif e["p"] < 0.01 and c["p"] < 0.01:
            print("  In entrambi gli impulsi seguono la deriva: lo stesso")
            print("  meccanismo, e quelli del carpoforo sono artefatti di")
            print("  contatto.")
        elif e["p"] >= 0.01 and c["p"] >= 0.01:
            print("  In nessuno dei due gli impulsi seguono la deriva: il")
            print("  test non separa i meccanismi, e la domanda resta "
                  "aperta.")
        else:
            print("  Associazione nel carpoforo ma non negli elettrodi: "
                  "inatteso,")
            print("  da guardare caso per caso prima di concluderne "
                  "qualcosa.")
    scrivi_riepilogo(args.json, {
        "script": "impulsi_origine",
        "ore": {nome: round(float(t[-1] / 3600), 2)
                for nome, (t, _) in dati.items()},
        "impulsi": {nome: len(v) for nome, v in impulsi.items()},
        # LA DURATA ACCANTO AL CONTEGGIO.
        # Ampiezza e conteggio da soli non bastano a dire che forma
        # abbiano: un impulso di un secondo e uno di dieci minuti hanno
        # origini diverse anche a parita' di ampiezza.
        "durata_mediana_s": {
            nome: (round(float(np.median([d["durata_s"] for d in v])), 2)
                   if v else None)
            for nome, v in impulsi.items()},
        "controlli_accoppiati": accoppiati,
        "polarita": {nome: (None if v is None else
                            {"quota_positivi": round(v["quota"], 3),
                             "p": v["p"]})
                     for nome, v in polarita.items()},
        "carpoforo_contro_elettrodi": {
            "p_polarita_tutti": (pol_tutti or {}).get("p")
                                if "Elettrodi" in impulsi else None,
            "p_polarita_in_banda": (pol_banda or {}).get("p")
                                   if "Elettrodi" in impulsi else None,
        },
        "deriva": {nome: (None if v is None else {"p": v["p"]})
                   for nome, v in esiti.items()},
    })

    print()
    prova_di_potenza()


if __name__ == "__main__":
    main()
