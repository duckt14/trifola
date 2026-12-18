#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Integrita' di una registrazione, e natura vera degli eventi trovati.

PERCHE' QUESTO SCRIPT ESISTE.
Sulla registrazione notturna due rilevatori hanno dato risposte che non
possono essere entrambe vere:

  - segment_harvest ha trovato 25 "gradini" in 4 ore, di ampiezza mediana
    13.5 uV e fino a 24.4 uV;
  - eventi_rapidi, con una soglia di 2.49 uV cioe' dieci volte piu' bassa,
    ne ha trovato UNO in sette ore.

Non e' un dettaglio: e' un fattore venticinque. E la spiegazione non puo'
essere la sensibilita', perche' il secondo rilevatore era il piu' sensibile
dei due. La differenza e' nella DURATA che i due misurano:

  - il raccolto guarda la differenza fra due campioni consecutivi, quindi
    vede solo cio' che avviene in 0.2 secondi;
  - eventi_rapidi confronta le mediane di due finestre da 30 secondi,
    quindi un picco che dura un solo campione non sposta nessuna mediana e
    per lui non esiste.

Ne segue una previsione controllabile: i 25 gradini del raccolto durano un
campione o due. Se e' cosi' non sono spike biologici, perche' uno spike di
Schizophyllum dura minuti, e non sono nemmeno gradini di contatto, perche'
un gradino per definizione resta. Sono disturbi di lettura.

Questo script misura quella durata invece di discuterne, e in piu' verifica
se i disturbi stanno attaccati ai buchi della registrazione: il computer e'
andato in standby, e un campione corrotto al bordo di un buco e' il
disturbo piu' banale che esista.

COSA STAMPA
  [1] quanto della registrazione esiste davvero, e dove sono i buchi
  [2] la durata degli eventi, in campioni: la misura decisiva
  [3] se gli eventi stanno vicino ai bordi dei buchi piu' del caso
  [4] prova di potenza: lo stesso test su dati finti di natura nota

Uso:
    python diagnostics/integrita_registrazione.py --raw-root raw_data
    python diagnostics/integrita_registrazione.py --raw-root raw_data --solo-potenza
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402

# --------------------------------------------------------------- SOGLIE ----
# Un buco e' un intervallo fra due campioni molto piu' lungo del passo
# nominale. Cinque volte il passo: tollera il jitter dell'USB, non tollera
# un campione perso.
BUCO_IN_PASSI = 5.0

# Un evento e' un salto fra campioni consecutivi oltre questa soglia, in
# unita' di dispersione robusta delle differenze consecutive. E' lo stesso
# criterio del raccolto, riprodotto qui per poterlo misurare.
SALTO_IN_SIGMA = 6.0

# Un evento "e' finito" quando il segnale e' tornato entro questa frazione
# del salto iniziale. Mezzo salto: generoso, non si pretende il ritorno
# esatto alla linea di base.
FRAZIONE_RITORNO = 0.5

# Oltre questa durata un evento non e' piu' un disturbo di lettura: e'
# qualcosa che il segnale ha fatto davvero. Due secondi, dieci campioni a
# 5 Hz, cioe' dieci letture indipendenti dell'ADC che concordano.
DURATA_NON_DISTURBO_S = 2.0

# Vicino a un buco: entro questo tempo dal bordo.
VICINANZA_BUCO_S = 5.0

SORTEGGI = 2000


# ----------------------------------------------------------- LETTURA -------
def carica(radice):
    """Legge la registrazione tenendo i due orologi separati.

    I due orologi dicono cose diverse e vanno confrontati, non mescolati:
      - t          e' l'orologio del PC, e si ferma se il PC va in standby;
      - timestamp_ns e' il contatore della ESP32, che non si ferma mai.
    Se il secondo avanza e il primo no, i campioni sono stati prodotti e
    buttati via: persi davvero, non mai nati.
    """
    percorsi = sorted(Path(radice).rglob("data_*.csv"))
    if not percorsi:
        return None
    pezzi = []
    for percorso in percorsi:
        try:
            frame = pd.read_csv(percorso)
        except Exception:
            continue
        canali = [c for c in frame.columns if c.lower().startswith("channel")]
        if not canali or "timestamp_ns" not in frame.columns:
            continue
        tenute = ["timestamp_ns"] + canali + (["t"] if "t" in frame else [])
        pezzi.append(frame[tenute])
    if not pezzi:
        return None

    tutto = pd.concat(pezzi, ignore_index=True).sort_values("timestamp_ns")
    canali = [c for c in tutto.columns if c.lower().startswith("channel")]
    tempo = tutto["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    segnale = tutto[canali].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    orologio_pc = (tutto["t"].to_numpy(dtype=np.float64)
                   if "t" in tutto else None)
    return tempo - tempo[0], segnale, orologio_pc, len(percorsi)


# ------------------------------------------------------------- BUCHI -------
def trova_buchi(tempo, passo):
    """Indici i tali che fra i e i+1 manca del tempo."""
    salti = np.diff(tempo)
    dove = np.flatnonzero(salti > BUCO_IN_PASSI * passo)
    return dove, salti[dove]


# ------------------------------------------------------------ EVENTI -------
def dispersione_robusta(valori):
    v = valori[np.isfinite(valori)]
    if len(v) < 10:
        return float("nan")
    return 1.4826 * float(np.median(np.abs(v - np.median(v))))


def trova_salti(segnale, bordi_buchi):
    """Salti fra campioni consecutivi, come li vede il raccolto.

    I salti che cadono sul bordo di un buco vengono segnati ma non esclusi:
    sapere quanti sono e' il punto del test [3].
    """
    differenze = np.diff(segnale)
    sigma = dispersione_robusta(differenze)
    if not np.isfinite(sigma) or sigma <= 0:
        return np.array([], dtype=int), float("nan"), float("nan")
    soglia = SALTO_IN_SIGMA * sigma
    indici = np.flatnonzero(np.abs(differenze) > soglia)
    return indici, sigma, soglia


def misura_durata(segnale, indice, passo, massimo_campioni=600):
    """Quanti campioni l'evento resta spostato.

    Si misura il salto fra i e i+1, poi si cammina avanti finche' il
    segnale non e' rientrato entro mezza ampiezza del salto rispetto al
    livello di partenza. Il livello di partenza e' la mediana dei campioni
    che precedono: un singolo campione non puo' definirlo.
    """
    partenza = max(0, indice - 25)
    base = float(np.median(segnale[partenza:indice + 1]))
    salto = float(segnale[indice + 1] - base)
    if salto == 0:
        return 0.0, 0.0
    limite = abs(salto) * FRAZIONE_RITORNO
    fine = min(len(segnale), indice + 1 + massimo_campioni)
    campioni = 0
    for j in range(indice + 1, fine):
        if abs(segnale[j] - base) < limite:
            break
        campioni += 1
    return campioni * passo, abs(salto)


# ------------------------------------------------- VICINANZA AI BUCHI -----
def distanza_dai_bordi(tempi_eventi, tempi_bordi):
    if len(tempi_bordi) == 0:
        return np.full(len(tempi_eventi), np.inf)
    bordi = np.sort(np.asarray(tempi_bordi, dtype=np.float64))
    pos = np.searchsorted(bordi, tempi_eventi)
    pos = np.clip(pos, 1, len(bordi) - 1) if len(bordi) > 1 else np.zeros(
        len(tempi_eventi), dtype=int)
    sinistra = bordi[np.clip(pos - 1, 0, len(bordi) - 1)]
    destra = bordi[np.clip(pos, 0, len(bordi) - 1)]
    return np.minimum(np.abs(tempi_eventi - sinistra),
                      np.abs(tempi_eventi - destra))


def test_vicinanza(tempi_eventi, tempi_bordi, tempo_valido, seme=0):
    """Gli eventi stanno ai bordi dei buchi piu' di quanto farebbe il caso?

    Nullo: gli eventi cadono in istanti sorteggiati fra quelli davvero
    registrati (non fra 0 e la durata totale: dentro i buchi non c'e'
    nulla, e sorteggiare la' falserebbe il confronto a favore nostro).
    """
    if len(tempi_eventi) < 3 or len(tempi_bordi) == 0:
        return None
    rng = np.random.default_rng(seme)
    osservata = float(np.median(distanza_dai_bordi(tempi_eventi, tempi_bordi)))
    finte = np.empty(SORTEGGI)
    for k in range(SORTEGGI):
        sorteggio = rng.choice(tempo_valido, size=len(tempi_eventi),
                               replace=False)
        finte[k] = float(np.median(distanza_dai_bordi(sorteggio, tempi_bordi)))
    # piu' vicini del caso: quante volte il caso fa meglio o uguale
    p = float((np.sum(finte <= osservata) + 1) / (SORTEGGI + 1))
    return {"osservata_s": osservata,
            "attesa_s": float(np.median(finte)),
            "p": p}


# ------------------------------------------------------------ POTENZA -----
def _finta(nome, seme=11):
    """Costruisce una registrazione finta di natura nota.

    Rumore 0.4 uV come quello misurato davvero, deriva lenta di 20 uV, e
    sei buchi da dieci minuti che imitano lo standby del computer. I buchi
    sono distanziati perche' non si sovrappongano: se si sovrappongono
    resta validato un pezzo solo e la prova non prova niente.
    """
    fs, passo = 5.0, 0.2
    n = int(2.5 * 3600 * fs)
    rng = np.random.default_rng(seme)
    t = np.arange(n) / fs
    s = 100.0 + 20.0 * t / t[-1] + rng.normal(0, 0.4, n)

    larghezza_buco = int(600 * fs)
    bordi_idx = [int(x) for x in np.linspace(0.08, 0.88, 6) * n]
    tieni = np.ones(n, dtype=bool)
    for b in bordi_idx:
        tieni[b:b + larghezza_buco] = False

    if nome == "A_disturbi_ai_bordi":
        # un campione sballato appena PRIMA di ogni buco, cioe' dentro i
        # dati che restano: e' il campione corrotto dallo standby
        for b in bordi_idx:
            for off in (-8, -5):
                s[b + off] += 20.0
    elif nome == "B_disturbi_sparsi":
        # stessi disturbi, ma in istanti qualunque: serve a controllare che
        # il test sulla vicinanza non gridi al lupo sempre
        for i in rng.choice(np.flatnonzero(tieni)[5:-5], 12, replace=False):
            s[i] += 20.0
    elif nome == "C_gradini_di_contatto":
        # salto istantaneo che RESTA: l'artefatto da elettrodo che si muove
        for b in rng.choice(np.flatnonzero(tieni)[100:-100], 8,
                            replace=False):
            s[b:] += 20.0 * rng.choice([-1, 1])
    elif nome == "D_spike_lenti":
        for c in np.linspace(0.05, 0.95, 20) * t[-1]:
            d = t - c
            s += 20.0 * np.where(d < 0, 0.0,
                                 np.where(d < 60, d / 60.0,
                                          np.exp(-(d - 60) / 300.0)))
    # "E_nulla": si lascia il rumore

    tempo = t[tieni]
    return tempo - tempo[0], s[tieni], passo


def prova_di_potenza():
    """Lo stesso test su dati di natura nota.

    Un test che non trova niente vale qualcosa solo se si e' dimostrato
    capace di trovare qualcosa. Qui si costruiscono cinque registrazioni
    finte, con gli stessi buchi e lo stesso rumore della vera, e si guarda
    se lo script le distingue.

    ATTENZIONE AL CASO D. Il rilevatore usato qui, come quello del
    raccolto, guarda le differenze fra campioni consecutivi: sugli spike
    biologici lenti trova ZERO. Non e' un difetto di questo script, e' il
    motivo per cui esiste: dimostra che quel rilevatore non puo' essere
    usato per decidere se il fungo e' attivo, perche' sugli spike veri e'
    cieco. Puo' solo riconoscere i disturbi.
    """
    casi = {
        "A_disturbi_ai_bordi": ("12 campioni sballati, ai bordi dei buchi",
                                "trovati, durata 1 campione, VICINI"),
        "B_disturbi_sparsi": ("12 campioni sballati, in istanti qualunque",
                              "trovati, durata 1 campione, NON vicini"),
        "C_gradini_di_contatto": ("8 salti istantanei che restano",
                                  "trovati, durata lunga"),
        "D_spike_lenti": ("20 spike biologici, salita 60 s",
                          "ZERO: questo rilevatore e' cieco sugli spike"),
        "E_nulla": ("solo rumore", "zero"),
    }

    print("=" * 74)
    print("PROVA DI POTENZA")
    print("=" * 74)
    print("  Cinque registrazioni finte con rumore 0.4 uV e buchi come la")
    print("  vera. Lo script deve distinguerle. Se non le distingue, i suoi")
    print("  verdetti sulla registrazione vera non valgono niente.")
    print()

    for nome, (contenuto, atteso) in casi.items():
        tempo, segnale, passo = _finta(nome)
        print(f"  --- {nome}")
        print(f"      contiene : {contenuto}")
        print(f"      atteso   : {atteso}")
        esito = analizza(tempo, segnale, None, passo_forzato=passo,
                         silenzioso=True)
        if esito is None:
            print("      ottenuto : analisi non riuscita")
            print()
            continue
        righe = [f"{esito['n_eventi']} eventi"]
        if esito["n_eventi"]:
            righe.append(f"durata mediana {esito['durata_mediana_s']:.2f} s "
                         f"({esito['durata_mediana_s']/passo:.0f} campioni)")
            righe.append(f"{esito['quota_breve']*100:.0f}% sotto "
                         f"{DURATA_NON_DISTURBO_S:.0f} s")
        print(f"      ottenuto : {', '.join(righe)}")
        if esito["vicinanza"]:
            v = esito["vicinanza"]
            giudizio = "VICINI ai buchi" if v["p"] < 0.05 else "non vicini"
            print(f"                 distanza dal bordo "
                  f"{v['osservata_s']:.0f} s contro "
                  f"{v['attesa_s']:.0f} s attesi, p={v['p']:.4f} "
                  f"-> {giudizio}")
        print()


# ------------------------------------------------------------ ANALISI -----
def analizza(tempo, segnale, orologio_pc, passo_forzato=None,
             silenzioso=False):
    passo = passo_forzato or float(np.median(np.diff(tempo)))
    dove_buchi, lunghezze = trova_buchi(tempo, passo)
    tempi_bordi = np.concatenate([tempo[dove_buchi],
                                  tempo[dove_buchi + 1]]) if len(
        dove_buchi) else np.array([])

    if not silenzioso:
        atteso = int(round((tempo[-1] - tempo[0]) / passo)) + 1
        print(f"\n[1/4] Quanto della registrazione esiste davvero")
        print(f"      arco temporale coperto : {(tempo[-1]-tempo[0])/3600:.2f} h")
        print(f"      campioni presenti      : {len(segnale)}")
        print(f"      campioni attesi        : {atteso}")
        print(f"      presenti sul totale    : "
              f"{100.0*len(segnale)/max(atteso,1):.1f}%")
        print(f"      dati effettivi         : "
              f"{len(segnale)*passo/3600:.2f} h")
        # IL TRATTO CONTINUO PIU' LUNGO E' IL NUMERO CHE CONTA.
        # "il 30% dei campioni e' presente" fa pensare a dati sbriciolati,
        # ma trenta per cento in un blocco solo e' una registrazione buona
        # e corta, non una rovinata: tutte le analisi che chiedono
        # continuita' lavorano su quel blocco.
        tagli = np.concatenate([[0], dove_buchi + 1, [len(tempo)]])
        lunghi = np.diff(tagli)
        k = int(np.argmax(lunghi))
        print()
        print(f"      tratti continui        : {len(lunghi)}")
        print(f"      il piu' lungo          : "
              f"{lunghi[k]*passo/3600:.2f} h "
              f"({lunghi[k]} campioni), da "
              f"{tempo[tagli[k]]/3600:.2f} h")
        print(f"      quota nel piu' lungo   : "
              f"{100.0*lunghi[k]/len(segnale):.1f}% dei campioni validi")
        print()
        print(f"      buchi oltre {BUCO_IN_PASSI:.0f} passi : {len(dove_buchi)}")
        if len(dove_buchi):
            print(f"      tempo perso nei buchi  : "
                  f"{lunghezze.sum()/3600:.2f} h")
            print(f"      buco piu' lungo        : "
                  f"{lunghezze.max()/60:.1f} min")
            print()
            print(f"      {'inizio (h)':>12} {'durata':>12}")
            ordine = np.argsort(-lunghezze)[:10]
            for k in ordine:
                d = lunghezze[k]
                unita = f"{d/60:.1f} min" if d >= 60 else f"{d:.1f} s"
                print(f"      {tempo[dove_buchi[k]]/3600:>12.2f} {unita:>12}")
            if len(dove_buchi) > 10:
                print(f"      (mostrati i 10 piu' lunghi su {len(dove_buchi)})")
        # il confronto fra i due orologi
        if orologio_pc is not None and len(dove_buchi):
            print()
            print("      I due orologi ai bordi dei buchi:")
            print("      se avanzano insieme, il PC e la ESP32 si sono")
            print("      fermati insieme; se avanza solo quello della ESP32,")
            print("      i campioni sono stati prodotti e buttati via.")
            ordine = np.argsort(-lunghezze)[:5]
            print(f"      {'ESP32 (s)':>12} {'PC (s)':>12}  giudizio")
            for k in ordine:
                i = dove_buchi[k]
                d_esp = tempo[i + 1] - tempo[i]
                d_pc = orologio_pc[i + 1] - orologio_pc[i]
                if d_pc > 0.5 * d_esp:
                    g = "fermi insieme"
                else:
                    g = "campioni persi"
                print(f"      {d_esp:>12.1f} {d_pc:>12.1f}  {g}")

    # ---- eventi
    indici, sigma, soglia = trova_salti(segnale, dove_buchi)
    if not np.isfinite(sigma):
        return None

    # un salto che coincide con un bordo di buco non e' un salto del
    # segnale: e' la cucitura fra due pezzi. Si tiene l'informazione
    # separata invece di buttarla.
    sui_bordi = np.isin(indici, dove_buchi)
    interni = indici[~sui_bordi]

    # OGNI DISTURBO DA UN CAMPIONE PRODUCE DUE ATTRAVERSAMENTI: la salita e
    # la discesa. Contandoli tutti si raddoppia il numero di eventi.
    # Verificato sul sintetico: 12 disturbi iniettati -> 24 attraversamenti.
    # E' lo stesso errore che fa il raccolto, quindi i suoi "25 gradini"
    # vanno letti come una dozzina di disturbi.
    attraversamenti = len(interni)
    if len(interni):
        gruppi, corrente = [], [interni[0]]
        for i in interni[1:]:
            if i - corrente[-1] <= 3:
                corrente.append(i)
            else:
                gruppi.append(corrente)
                corrente = [i]
        gruppi.append(corrente)
        interni = np.array([g[0] for g in gruppi], dtype=int)

    if not silenzioso:
        print(f"\n[2/4] Durata degli eventi: la misura decisiva")
        print(f"      dispersione delle differenze consecutive: "
              f"{sigma:.3f} uV")
        print(f"      soglia a {SALTO_IN_SIGMA:.0f} sigma: {soglia:.2f} uV")
        print(f"      salti trovati          : {len(indici)}")
        print(f"      di cui sulla cucitura  : {int(sui_bordi.sum())} "
              f"(scartati: non sono salti del segnale)")
        print(f"      attraversamenti interni: {attraversamenti}")
        print(f"      eventi distinti        : {len(interni)}")
        print(f"      (un disturbo da un campione produce due")
        print(f"       attraversamenti, salita e discesa: contarli tutti")
        print(f"       raddoppia il numero di eventi, ed e' quello che fa")
        print(f"       il raccolto)")

    durate, ampiezze = [], []
    for i in interni:
        d, a = misura_durata(segnale, int(i), passo)
        durate.append(d)
        ampiezze.append(a)
    durate = np.array(durate)
    ampiezze = np.array(ampiezze)

    esito = {"n_eventi": len(interni), "sigma": sigma, "soglia": soglia,
             "n_buchi": len(dove_buchi), "vicinanza": None}

    if len(interni) == 0:
        if not silenzioso:
            print("      nessun evento interno: niente da classificare")
        return esito

    quota_breve = float(np.mean(durate < DURATA_NON_DISTURBO_S))
    esito.update({"durata_mediana_s": float(np.median(durate)),
                  "quota_breve": quota_breve,
                  "ampiezza_mediana": float(np.median(ampiezze))})

    if not silenzioso:
        print()
        print(f"      ampiezza mediana       : "
              f"{np.median(ampiezze):.1f} uV")
        print(f"      durata mediana         : {np.median(durate):.2f} s "
              f"({np.median(durate)/passo:.0f} campioni)")
        print(f"      durata massima         : {durate.max():.2f} s")
        print(f"      sotto {DURATA_NON_DISTURBO_S:.0f} s "
              f"({DURATA_NON_DISTURBO_S/passo:.0f} campioni): "
              f"{quota_breve*100:.0f}%")
        print()
        print("      distribuzione delle durate:")
        for lo, hi, etichetta in ((0, 1, "1 campione"),
                                  (1, 3, "2-3 campioni"),
                                  (3, 10, "4-10 campioni"),
                                  (10, 150, "2-30 s"),
                                  (150, 10**9, "oltre 30 s")):
            n_campioni = durate / passo
            q = int(np.sum((n_campioni >= lo) & (n_campioni < hi)))
            if q:
                print(f"        {etichetta:>14}: {q:>4d}  "
                      f"{'#' * min(40, q)}")

    # ---- vicinanza ai buchi
    tempi_eventi = tempo[interni]
    esito["vicinanza"] = test_vicinanza(tempi_eventi, tempi_bordi, tempo)

    if not silenzioso:
        print(f"\n[3/4] Gli eventi stanno attaccati ai buchi?")
        if esito["vicinanza"] is None:
            print("      non calcolabile (troppo pochi eventi o nessun buco)")
        else:
            v = esito["vicinanza"]
            print(f"      distanza mediana dal bordo piu' vicino:")
            print(f"        osservata            : {v['osservata_s']:.1f} s")
            print(f"        attesa dal caso      : {v['attesa_s']:.1f} s")
            print(f"        p                    : {v['p']:.4f}")
            if v["p"] < 0.05:
                print("      >>> GLI EVENTI SONO ATTACCATI AI BUCHI.")
                print("          Sono disturbi dello standby, non del fungo.")
            else:
                print("      gli eventi NON sono piu' vicini ai buchi del")
                print("      caso: lo standby non li spiega.")

    return esito


def verdetto(esito):
    print(f"\n[4/4] Verdetto")
    if esito is None or esito["n_eventi"] == 0:
        print("      Nessun evento misurabile. Il carpoforo asciutto, nei")
        print("      tratti validi, non ha prodotto salti sopra soglia.")
        return
    breve = esito["quota_breve"]
    vicini = (esito["vicinanza"] is not None
              and esito["vicinanza"]["p"] < 0.05)
    dur = esito["durata_mediana_s"]

    # LA VICINANZA AI BUCHI DECIDE PRIMA DELLA DURATA.
    # Se gli eventi stanno tutti attaccati alla cucitura, la loro durata
    # non serve a classificarli: sono il transitorio dell'interruzione, e
    # discutere se duri due o otto secondi non cambia la loro natura. La
    # versione precedente di questo verdetto guardava prima la durata e
    # finiva per dire "eventi misti, i lunghi meritano un esame" anche con
    # p=0.0005 sulla vicinanza: sbagliato.
    if vicini:
        v = esito["vicinanza"]
        print(f"      Tutti gli eventi stanno attaccati ai bordi")
        print(f"      dell'interruzione: distanza mediana "
              f"{v['osservata_s']:.1f} s contro")
        print(f"      {v['attesa_s']:.0f} s attesi dal caso (p={v['p']:.4f}).")
        print()
        print("      Sono il transitorio dell'interruzione, non attivita'")
        print("      del fungo. La loro durata e la loro ampiezza non")
        print("      vanno interpretate.")
        print()
        print("      CONSEGUENZA: nei tratti validi, lontano dalla")
        print("      cucitura, questa registrazione non contiene eventi")
        print("      sopra soglia. Non e' una prova che il fungo sia")
        print("      inattivo: e' una prova che in questi tratti non si e'")
        print("      visto niente, e i tratti sono corti.")
        return

    if breve > 0.8:
        print(f"      Il {breve*100:.0f}% degli eventi dura meno di "
              f"{DURATA_NON_DISTURBO_S:.0f} s")
        print(f"      (mediana {dur:.2f} s). Uno spike di Schizophyllum dura")
        print("      minuti, un gradino di contatto resta. Questi non fanno")
        print("      ne' l'una ne' l'altra cosa: sono disturbi di lettura.")
        if vicini:
            print("      La vicinanza ai buchi lo conferma: vengono dallo")
            print("      standby del computer.")
        else:
            print("      Non vengono dai buchi, quindi hanno un'altra")
            print("      origine: cavo, alimentazione, o rete a 50 Hz.")
        print()
        print("      CONSEGUENZA PER IL RACCOLTO: i gradini che")
        print("      segment_harvest conta e usa per respingere i blocchi")
        print("      sono di questa natura. La soglia va alzata, oppure il")
        print("      rilevatore va reso insensibile agli eventi da un")
        print("      campione.")
    elif breve < 0.3:
        print(f"      Il {(1-breve)*100:.0f}% degli eventi dura piu' di "
              f"{DURATA_NON_DISTURBO_S:.0f} s")
        print(f"      (mediana {dur:.2f} s). Questa e' la durata di qualcosa")
        print("      che il segnale ha fatto davvero. Vanno classificati con")
        print("      eventi_rapidi, che ne misura la forma.")
    else:
        print(f"      Eventi misti: {breve*100:.0f}% brevi, "
              f"{(1-breve)*100:.0f}% lunghi.")
        print("      I brevi sono disturbi, i lunghi meritano eventi_rapidi.")


def main():
    parser = argparse.ArgumentParser(
        description="Integrita' della registrazione e durata degli eventi")
    parser.add_argument("--raw-root", default="raw_data")
    parser.add_argument("--salta-ore", type=float, default=0.0)
    parser.add_argument("--solo-potenza", action="store_true",
                        help="esegue solo la prova di potenza e si ferma")
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    if args.solo_potenza:
        prova_di_potenza()
        return

    dati = carica(args.raw_root)
    if dati is None:
        print(f"Nessun dato leggibile sotto {args.raw_root}")
        sys.exit(1)
    tempo, segnale, orologio_pc, n_file = dati

    if args.salta_ore > 0:
        dentro = tempo >= args.salta_ore * 3600
        if dentro.sum() < 100:
            print("Scartando quelle ore non resta abbastanza")
            sys.exit(1)
        tempo = tempo[dentro] - tempo[dentro][0]
        segnale = segnale[dentro]
        if orologio_pc is not None:
            orologio_pc = orologio_pc[dentro]

    print("=" * 74)
    print("INTEGRITA' DELLA REGISTRAZIONE E NATURA DEGLI EVENTI")
    print("=" * 74)
    print(f"  {n_file} file, {len(segnale)} campioni")
    print(f"  segnale da {segnale.min():.1f} a {segnale.max():.1f} uV")

    esito = analizza(tempo, segnale, orologio_pc)
    verdetto(esito)

    scrivi_riepilogo(args.json, {
        "script": "integrita_registrazione",
        "radice": args.raw_root,
        "file": int(n_file),
        "campioni": int(len(segnale)),
        "ore": round(float(tempo[-1] / 3600), 2),
        "buchi": int(esito["n_buchi"]) if esito else None,
        "eventi": int(esito["n_eventi"]) if esito else None,
        "soglia_uV": (round(float(esito["soglia"]), 2)
                      if esito and esito.get("soglia") is not None else None),
        "durata_mediana_s": (esito or {}).get("durata_mediana_s"),
        "p_vicinanza_ai_buchi": ((esito or {}).get("vicinanza") or {}).get("p"),
    })

    print()
    prova_di_potenza()


if __name__ == "__main__":
    main()
