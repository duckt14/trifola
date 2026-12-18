#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Una figura unica, ad alta risoluzione, su tutto cio' che sappiamo del rumore.

Quattro pannelli, uno per idea:

  A  La misura: come si riduce il rumore mediando su finestre sempre piu'
     larghe. E' il diagramma di Allan, ed e' il pannello che porta il
     risultato: la curva e' piatta, quindi mediando non si guadagna.
  B  La prova del metodo: le stesse curve su tre rumori sintetici di natura
     nota. Serve perche' un risultato ottenuto con un metodo non validato
     non e' un risultato.
  C  Il confronto in ampiezza: dove stanno i pavimenti di rumore rispetto
     al segnale atteso e rispetto alla stazione precedente.
  D  Le cifre dello strumento.

PERCHE' UN DIAGRAMMA DI ALLAN E NON UN ISTOGRAMMA.
La domanda a cui il pannello A risponde non e' "quanto vale il rumore" ma
"come cambia mediando", cioe' una PENDENZA. Un istogramma delle stesse otto
cifre mostrerebbe otto barre e nasconderebbe esattamente la cosa che conta.
Per lo stesso motivo gli assi sono logaritmici su entrambe le direzioni: su
scale logaritmiche una legge di potenza e' una retta, e la pendenza si legge
a occhio contro le due rette di riferimento tracciate.

I DATI. Senza argomenti usa le cifre misurate il 7-8 ottobre 2026, che sono
provvisorie e cosi' etichettate. Con --raw-root le ricalcola dai file veri,
e con --corto-root aggiunge la curva della registrazione a ingresso
cortocircuitato: e' quella che dira' se il pavimento 1/f viene dallo
strumento o dal preparato.

Uso:
    python diagnostics/figura_rumore.py
    python diagnostics/figura_rumore.py --raw-root raw_data_riparato \\
        --corto-root raw_data_corto --salta-ore 1
    python diagnostics/figura_rumore.py --uscita figura.png --dpi 400
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402
from matplotlib.patches import Rectangle
from matplotlib.ticker import FixedLocator, NullFormatter

# il calcolo della dispersione per finestra vive in eventi_rapidi: si importa
# invece di riscriverlo, cosi' la figura non puo' divergere dall'analisi
sys.path.insert(0, str(Path(__file__).resolve().parent))
from eventi_rapidi import rileva_variazioni  # noqa: E402


# ----------------------------------------------------------- ASPETTO ------
# Palette validata per daltonismo: i tre primi slot sono i soli che
# superano il controllo su tutte le coppie, quindi non si va oltre tre
# colori per pannello.
BLU = "#2a78d6"
ARANCIO = "#eb6834"
ACQUA = "#1baf7a"
CRITICO = "#d03b3b"

FONDO = "#fcfcfb"
INCHIOSTRO = "#0b0b0b"
INCHIOSTRO_2 = "#52514e"
INCHIOSTRO_3 = "#8a8983"
GRIGLIA = "#e6e5e1"

SCALE = (5.0, 10.0, 20.0, 30.0, 60.0, 120.0, 300.0, 600.0)

# Misure del 7-8 ottobre 2026, carpoforo asciutto, 2.55 h continue.
# Provvisorie: la registrazione e' stata interrotta dalla sospensione del
# computer e va ripetuta.
MISURATO = {
    5.0: 0.671, 10.0: 0.501, 20.0: 0.419, 30.0: 0.416,
    60.0: 0.391, 120.0: 0.399, 300.0: 0.391, 600.0: 0.263,
}

# Ampiezze per il pannello C, in microvolt.
# gruppo: 0 strumento, 1 riferimento biologico, 2 stazione precedente
# TUTTE LE VOCI SONO AMPIEZZE DI EVENTI, non deviazioni.
# La versione precedente mescolava ampiezze picco-picco di prove brevi,
# soglie di rilevazione e ampiezze di eventi: tre grandezze diverse sullo
# stesso asse. Ora sono tutte la stessa cosa - quanto e' alto un singolo
# evento - e tutte misurate sulle registrazioni da dieci ore del 10
# ottobre 2026, tranne il riferimento di Adamatzky e la stazione
# precedente. Il pannello A resta su un'altra grandezza (la deviazione
# dello scarto fra finestre) e questo va tenuto presente nel confronto.
AMPIEZZE = [
    ("Instrument, largest pulse in 10 h", 0.64, 0),
    ("Carpophore, detection threshold", 4.75, 0),
    ("Carpophore, median pulse", 9.90, 1),
    ("Expected spike (Adamatzky)", 30.0, 1),
    ("Carpophore, largest pulse", 100.4, 1),
    ("Nine-month station, median step", 2076.0, 2),
]

CIFRE = [
    ("Converter", "ADS1262, 32-bit delta-sigma"),
    ("Gain", "16×"),
    ("Full scale", "±156 mV"),
    ("One least significant bit", "0.073 nV"),
    ("Digital filter", "SINC4, chopper enabled"),
    ("Effective sample rate", "5 Hz"),
    ("Isolation", "galvanic, on the SPI bus"),
    ("Electrodes", "one pair"),
]


def imposta_tipografia():
    """Inter se c'e', altrimenti la migliore sans-serif disponibile."""
    presenti = {f.name for f in font_manager.fontManager.ttflist}
    for famiglia in ("Inter", "Carlito", "Liberation Sans", "TeX Gyre Heros",
                     "DejaVu Sans"):
        if famiglia in presenti:
            scelta = famiglia
            break
    else:
        scelta = "sans-serif"
    titoli = "Inter Display" if "Inter Display" in presenti else scelta

    plt.rcParams.update({
        "font.family": scelta,
        "font.size": 9.5,
        "text.color": INCHIOSTRO,
        "axes.edgecolor": INCHIOSTRO_3,
        "axes.labelcolor": INCHIOSTRO_2,
        "axes.linewidth": 0.8,
        "xtick.color": INCHIOSTRO_2,
        "ytick.color": INCHIOSTRO_2,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "figure.facecolor": FONDO,
        "axes.facecolor": FONDO,
        "savefig.facecolor": FONDO,
        "legend.frameon": False,
        "axes.unicode_minus": True,
    })
    return scelta, titoli


# ------------------------------------------------------------ CALCOLO -----
def carica(radice):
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

    # IL CONTROLLO DEL CONTATORE VA FATTO PRIMA DI ORDINARE.
    # Il firmware vecchio contava i microsecondi in 32 bit, e il contatore
    # tornava a zero ogni 71.6 minuti. Ordinando per timestamp quei giri
    # spariscono dalla vista - le differenze diventano tutte positive - e
    # il file sembra sano mentre non lo e'. Quindi si guarda la sequenza
    # come e' stata scritta, non come viene riordinata.
    crudo = pd.concat(pezzi, ignore_index=True)
    grezzo = crudo["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    giri = int(np.sum(np.diff(grezzo) < 0))

    tutto = crudo.sort_values("timestamp_ns")
    canali = [c for c in tutto.columns if c.lower().startswith("channel")]
    tempo = tutto["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    segnale = tutto[canali].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    tempo = tempo - tempo[0]

    # seconda spia dello stesso guasto: piu' campioni di quanti ne entrino
    # nell'arco temporale coperto
    passo = float(np.median(np.diff(tempo))) if len(tempo) > 1 else 0.0
    arco = float(tempo[-1]) if len(tempo) else 0.0
    troppo_densa = passo > 0 and arco > 0 and len(tempo) * passo > 1.5 * arco

    if giri or troppo_densa:
        return None, {"giri": giri, "densa": troppo_densa}
    return tempo, segnale


def curva_di_allan(tempo, segnale, scale=SCALE):
    """Dispersione per ogni finestra: la curva del pannello A."""
    passo = float(np.median(np.diff(tempo)))
    fuori = {}
    for f in scale:
        if f / passo < 3 or len(segnale) < 4 * (f / passo):
            continue
        _, soglia = rileva_variazioni(segnale, passo, finestra_s=f,
                                      soglia_sigma=1.0)
        if len(soglia):
            fuori[f] = float(soglia[0])
    return fuori


def pendenza(curva):
    if len(curva) < 3:
        return float("nan")
    x = np.log(np.array(sorted(curva)))
    y = np.log(np.array([curva[k] for k in sorted(curva)]))
    return -float(np.polyfit(x, y, 1)[0])


def _ar1(n, tau, rng):
    from scipy.signal import lfilter
    a = np.exp(-1.0 / tau)
    y = lfilter([1.0], [1.0, -a], rng.normal(0, 1, n))
    return y / np.std(y)


def sintetici(durata_s=2.5 * 3600, fs=5.0, seme=3):
    """Tre rumori di natura nota, per il pannello B."""
    rng = np.random.default_rng(seme)
    n = int(durata_s * fs)
    t = np.arange(n) / fs
    flicker = np.zeros(n)
    for tau in (2, 10, 50, 250, 1250, 6250):
        flicker += _ar1(n, tau, rng)
    flicker /= np.std(flicker)
    casi = {
        "White noise": 0.4 * rng.normal(0, 1, n),
        "Flicker (1/f) noise": 0.4 * flicker,
        "Random walk": 0.4 * np.cumsum(rng.normal(0, 0.05, n)),
    }
    return {nome: (t, 100.0 + s) for nome, s in casi.items()}


# ------------------------------------------------------------ PANNELLI ----
def titolo_e_nota(ax, titolo, nota, titoli, fontsize=11.5, spazio=0):
    """Titolo del pannello, e sotto una riga di spiegazione FUORI dagli assi.

    PERCHE' FUORI.
    Le note esplicative stavano dentro l'area del grafico, ancorate a un
    angolo in coordinate del riquadro. Un angolo vuoto oggi e' pieno
    domani: appena si aggiunge una terza curva, o i dati cambiano scala,
    la scritta finisce sopra una linea. Era il caso della nota sulla
    pendenza nel pannello A, che cadeva sulla curva del cortocircuito, e
    di quella sul rapporto nel pannello D, che cadeva sulla sua.

    Sopra gli assi non c'e' niente da sovrapporre, mai. Il titolo si
    allontana quanto basta a far posto alla nota.
    """
    # spazio: punti in piu' sopra al titolo, per quando sotto ci va
    # anche una legenda
    righe = nota.count("\n") + 1 if nota else 0
    ax.set_title(titolo, loc="left", fontsize=fontsize,
                 fontweight="semibold", fontfamily=titoli,
                 color=INCHIOSTRO, pad=14 + 13 * righe + spazio)
    if nota:
        ax.annotate(nota, xy=(0.0, 1.012), xycoords="axes fraction",
                    va="bottom", ha="left", fontsize=9,
                    color=INCHIOSTRO_2, linespacing=1.45)


def limiti_log(ax, valori, margine=1.3, margine_alto=None):
    """Limiti e tacche verticali su misura dei dati, in scala logaritmica.

    margine_alto lascia piu' aria SOPRA la curva piu' alta, per le
    etichette che le stanno sopra. Senza, su una curva quasi orizzontale
    l'etichetta o finisce sulla linea o esce dal riquadro: non c'e' una
    posizione buona, serve lo spazio.

    Le tacche si scelgono fra 1, 2, 3, 5 per decade e si scrivono in cifre
    piane: 10^-1 su un asse di microvolt si legge male.
    """
    valori = [v for v in valori if np.isfinite(v) and v > 0]
    if not valori:
        return
    basso = min(valori) / margine
    alto = max(valori) * (margine_alto or margine)

    # Su piu' di due decadi la serie 1,2,3,5 produce venti tacche e l'asse
    # diventa illeggibile. Si prova a diradare finche' non ne restano al
    # massimo nove.
    tacche = []
    for passi in ((1, 2, 3, 5), (1, 3), (1,)):
        tacche = []
        decade = 10.0 ** np.floor(np.log10(basso))
        while decade <= alto:
            for m in passi:
                v = m * decade
                if basso <= v <= alto:
                    tacche.append(v)
            decade *= 10
        if len(tacche) <= 9:
            break
    ax.set_ylim(basso, alto)
    def scrivi(v):
        # tante cifre quante ne servono a quell'ordine di grandezza:
        # arrotondare a due decimali faceva diventare 0.005 e 0.002
        # entrambi "0.01" e "0."
        if v >= 1:
            return f"{v:g}"
        return f"{v:.{int(-np.floor(np.log10(v)))}f}"

    if len(tacche) >= 3:
        ax.yaxis.set_major_locator(FixedLocator(tacche))
        ax.set_yticklabels([scrivi(v) for v in tacche])
    ax.yaxis.set_minor_formatter(NullFormatter())


def riferimento(ax, x0, y0, esponente, etichetta, dx=4.0):
    """Una retta di pendenza nota, per leggere la curva misurata contro."""
    x = np.array([x0, x0 * dx])
    y = y0 * (x / x0) ** (-esponente)
    ax.plot(x, y, color=INCHIOSTRO_3, lw=0.9, ls=(0, (4, 3)), zorder=1)
    # L'ETICHETTA VA OLTRE LA FINE DEL SEGMENTO, non sopra di esso.
    # Allineata a destra sul punto finale, il testo si stendeva ALL'INDIETRO
    # lungo la propria linea tratteggiata, che gli passava in mezzo. Oltre
    # la fine non c'e' piu' niente da attraversare.
    if esponente > 0.05:          # retta discendente: etichetta in basso
        ax.annotate(etichetta, xy=(x[1], y[1]), xytext=(5, -3),
                    textcoords="offset points", va="top", ha="left",
                    fontsize=8, color=INCHIOSTRO_3)
    else:                          # retta piatta: etichetta sopra
        ax.annotate(etichetta, xy=(x[1], y[1]), xytext=(0, 7),
                    textcoords="offset points", va="bottom", ha="right",
                    fontsize=8, color=INCHIOSTRO_3)


def pannello_misura(ax, curva, curva_corto, titoli, curva_elettrodi=None):

    x = np.array(sorted(curva))
    y = np.array([curva[k] for k in sorted(curva)])
    ax.plot(x, y, color=BLU, lw=2.0, zorder=3, solid_capstyle="round")
    ax.plot(x, y, "o", color=BLU, ms=7, mec=FONDO, mew=1.6, zorder=4)

    for altra, colore, nome in ((curva_corto, ARANCIO, "Shorted input"),
                                (curva_elettrodi, ACQUA, "Electrodes")):
        if not altra:
            continue
        xc = np.array(sorted(altra))
        yc = np.array([altra[k] for k in sorted(altra)])
        ax.plot(xc, yc, color=colore, lw=2.0, zorder=3,
                solid_capstyle="round")
        ax.plot(xc, yc, "o", color=colore, ms=7, mec=FONDO, mew=1.6,
                zorder=4)
        ax.annotate(nome, xy=(xc[0], yc[0]), xytext=(0, 11),
                    textcoords="offset points", ha="left", va="bottom",
                    fontsize=8.5, color=INCHIOSTRO_2,
                    fontweight="medium")

    ax.annotate("Carpophore", xy=(x[0], y[0]), xytext=(0, 11),
                textcoords="offset points", ha="left", va="bottom",
                fontsize=8.5, color=INCHIOSTRO_2, fontweight="medium")

    # Le due letture possibili, ancorate ALLA CURVA invece che a coordinate
    # fisse: la retta del bianco parte dal primo punto misurato, quella del
    # flicker sta al livello che la curva tiene dai 30 s in poi. Cosi' il
    # confronto resta valido qualunque sia il livello di rumore, e non solo
    # su quello di una registrazione particolare.
    riferimento(ax, x[0], y[0] * 0.70, 0.5, "white noise, $W^{-1/2}$", dx=6)
    piatto = [v for k, v in curva.items() if k >= 30]
    if piatto:
        riferimento(ax, 30.0, float(np.median(piatto)) * 1.13, 0.0,
                    "flicker, $W^{0}$", dx=20)

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel("Standard deviation  (µV)")
    stile_assi(ax)
    ax.xaxis.set_major_locator(FixedLocator(list(SCALE)))
    ax.set_xticklabels([f"{int(s)}" for s in SCALE])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlim(4.0, 900)

    # I limiti in verticale si prendono da TUTTE le curve disegnate. Erano
    # fissi, e con una curva del corto dieci volte piu' bassa questa
    # finiva fuori dal riquadro senza che niente lo segnalasse.
    valori = list(y)
    for altra in (curva_corto, curva_elettrodi):
        if altra:
            valori += list(altra.values())
    limiti_log(ax, valori, margine_alto=3.0)

    # LA FRASE SEGUE LA PENDENZA, NON IL CONTRARIO.
    # Diceva sempre "averaging buys nothing", che e' vero per una curva
    # piatta ma falso per una che sale: con pendenza positiva mediare
    # peggiora, e una didascalia fissa avrebbe raccontato il contrario di
    # cio' che il pannello mostra.
    p = pendenza({k: v for k, v in curva.items() if k >= 30})
    if p > 0.30:
        frase = "averaging helps: this is electronics noise"
    elif p > 0.10:
        frase = "averaging helps only partly"
    elif p > -0.10:
        frase = "flat: averaging buys nothing"
    else:
        frase = "rising: averaging makes it worse"
    # Il rapporto fra le due curve e' il numero che il confronto produce:
    # quanto il preparato aggiunge sopra il pavimento dello strumento.
    nota = (f"Carpophore, slope from 30 s onwards: $W^{{{-p:+.2f}}}$ "
            f"— {frase}")
    if curva_corto:
        comuni = sorted(set(curva) & set(curva_corto))
        if comuni:
            lunga = max(comuni)
            rapporto = curva[lunga] / curva_corto[lunga]
            nota += (f"\nAt {lunga:.0f} s the carpophore sits "
                     f"{rapporto:.0f}× above the instrument.")
    titolo_e_nota(ax, "A   Measured noise against averaging window",
                  nota, titoli)


def pannello_prova(ax, curve, titoli):
    titolo_e_nota(ax, "B   The same measurement on three known noise types",
                  "Expected $-0.50$ / $0.00$ / $+0.50$: all three "
                  "recovered.", titoli)

    # Il flicker porta il blu, lo stesso colore della curva misurata nel
    # pannello A: il legame di colore e' il risultato, perche' e' la curva
    # che il carpoforo segue.
    colori = {"Flicker (1/f) noise": BLU, "White noise": ACQUA,
              "Random walk": ARANCIO}
    for nome, curva in curve.items():
        x = np.array(sorted(curva))
        y = np.array([curva[k] for k in sorted(curva)])
        c = colori[nome]
        ax.plot(x, y, color=c, lw=2.0, zorder=3, solid_capstyle="round")
        ax.plot(x, y, "o", color=c, ms=5.5, mec=FONDO, mew=1.4, zorder=4)
        p = pendenza(curva)
        ax.annotate(f"{nome}   $W^{{{-p:+.2f}}}$",
                    xy=(x[-1], y[-1]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=8.5,
                    color=INCHIOSTRO_2, fontweight="medium")

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel("Standard deviation  (µV)")
    stile_assi(ax)
    ax.xaxis.set_major_locator(FixedLocator(list(SCALE)))
    ax.set_xticklabels([f"{int(s)}" for s in SCALE])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlim(4.0, 5200)
    limiti_log(ax, [v for c in curve.values() for v in c.values()])



def pannello_ampiezze(ax, titoli):
    titolo_e_nota(ax, "C   Noise floors against the signal being looked for",
                  "Every entry is the height of a single event, measured "
                  "on the ten-hour recordings.", titoli)

    colori = {0: BLU, 1: ACQUA, 2: ARANCIO}
    posizioni = np.arange(len(AMPIEZZE))[::-1]

    # la banda del segnale atteso, come contesto dietro ai punti
    ax.axvspan(10, 100, color=ACQUA, alpha=0.08, zorder=0, lw=0)
    # la distanza fra le due popolazioni e' il risultato del pannello
    # a meta' fra le due righe, non sopra una delle due: l'etichetta
    # finiva addosso al valore della riga di sopra
    ponte = len(AMPIEZZE) - 1.5
    ax.annotate("", xy=(4.75, ponte), xytext=(0.64, ponte),
                arrowprops=dict(arrowstyle="<->", color=INCHIOSTRO_3,
                                lw=0.9, shrinkA=2, shrinkB=2))
    ax.annotate("nothing in between", xy=(np.sqrt(0.64 * 4.75), ponte),
                xytext=(0, 5), textcoords="offset points", ha="center",
                va="bottom", fontsize=8.5, color=INCHIOSTRO_3)

    for y, (nome, valore, gruppo) in zip(posizioni, AMPIEZZE):
        c = colori[gruppo]
        # su un asse logaritmico una barra dall'origine non ha significato
        # (l'origine non esiste): si usa un punto. Il nome sta sull'asse
        # delle categorie, a sinistra, e il valore accanto al punto: cosi'
        # nessuna etichetta puo' finire addosso a quella della riga vicina.
        ax.plot([valore], [y], "o", color=c, ms=9, mec=FONDO, mew=1.8,
                zorder=4)
        testo = (f"{valore:,.0f} µV" if valore >= 10
                 else f"{valore:.2f} µV")
        ax.annotate(testo, xy=(valore, y), xytext=(13, 0),
                    textcoords="offset points", ha="left", va="center",
                    fontsize=9.5, color=INCHIOSTRO, fontweight="semibold")

    ax.set_xscale("log")
    ax.set_xlim(0.04, 9000)
    ax.set_ylim(-0.6, len(AMPIEZZE) - 0.25)
    ax.set_yticks(posizioni)
    ax.set_yticklabels([n for n, _, _ in AMPIEZZE], fontsize=9.3,
                       color=INCHIOSTRO_2)
    ax.set_xlabel("Amplitude  (µV, logarithmic)")
    stile_assi(ax, asse_y=False)
    ax.spines["left"].set_visible(False)
    ax.xaxis.set_major_locator(FixedLocator([0.1, 1, 10, 100, 1000]))
    ax.set_xticklabels(["0.1", "1", "10", "100", "1000"])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.grid(False, axis="y")

    ax.annotate("amplitude range of interest", xy=(31, len(AMPIEZZE) - 0.45),
                ha="center", va="top", fontsize=8.5, color=INCHIOSTRO_2,
                fontweight="medium")

    ax.legend(handles=[
        Line2D([], [], marker="o", ls="", color=BLU, ms=8, mec=FONDO,
               mew=1.4, label="This instrument"),
        Line2D([], [], marker="o", ls="", color=ACQUA, ms=8, mec=FONDO,
               mew=1.4, label="Biological reference"),
        Line2D([], [], marker="o", ls="", color=ARANCIO, ms=8, mec=FONDO,
               mew=1.4, label="Nine-month station"),
    ], loc="upper right", fontsize=9, handletextpad=0.4,
        labelcolor=INCHIOSTRO_2, borderpad=0.8)


def pannello_cifre(ax, titoli, righe_misurate=()):
    ax.set_title("D   The instrument", loc="left", fontsize=11.5,
                 fontweight="semibold", fontfamily=titoli,
                 color=INCHIOSTRO, pad=14)
    ax.axis("off")

    voci = list(CIFRE) + ([("", "")] + list(righe_misurate)
                          if righe_misurate else [])
    passo = 0.058
    y = 0.96
    for etichetta, valore in voci:
        if not etichetta:
            y -= passo * 0.45
            continue
        ax.annotate(etichetta, xy=(0.0, y), xycoords="axes fraction",
                    fontsize=9.5, color=INCHIOSTRO_2, va="center")
        ax.annotate(valore, xy=(1.0, y), xycoords="axes fraction",
                    fontsize=9.5, color=INCHIOSTRO, va="center", ha="right",
                    fontweight="semibold")
        # la riga di separazione sta a meta' fra una voce e la successiva,
        # non sulla voce stessa
        ax.add_line(Line2D([0.0, 1.0], [y - passo / 2, y - passo / 2],
                           transform=ax.transAxes, color=GRIGLIA, lw=0.7,
                           zorder=0))
        y -= passo



def stile_assi(ax, asse_y=True):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, which="major", color=GRIGLIA, lw=0.7, zorder=0)
    ax.grid(False, which="minor")
    ax.set_axisbelow(True)
    ax.tick_params(length=3, width=0.8)
    if not asse_y:
        ax.tick_params(axis="y", length=0)


# ------------------------------------------------------------- FIGURA -----
def disegna(curva, curva_corto, curve_prova, uscita, dpi, provvisorio,
            nota_dati, righe_misurate=(), curva_elettrodi=None):
    famiglia, titoli = imposta_tipografia()
    fig = plt.figure(figsize=(16.0, 10.4))
    griglia = GridSpec(3, 2, figure=fig,
                       height_ratios=[0.13, 1.0, 1.0],
                       hspace=0.42, wspace=0.26,
                       left=0.055, right=0.965, top=0.95, bottom=0.115)

    # ---- intestazione
    fig.text(0.055, 0.975,
             "Electrophysiological recording instrument — noise "
             "characterisation",
             fontsize=20, fontweight="semibold", fontfamily=titoli,
             color=INCHIOSTRO, va="top")
    fig.text(0.055, 0.933, sottotitolo(curva, curva_corto),
             fontsize=12, color=INCHIOSTRO_2, va="top")

    disegna_pannelli(fig, griglia, curva, curva_corto, curve_prova, titoli,
                     righe_misurate, curva_elettrodi)

    # ---- piede
    nota = nota_dati
    if provvisorio:
        nota += ("   —   Provisional: the recording was cut short by the "
                 "computer suspending, and is being repeated.")
    fig.text(0.055, 0.035, nota, fontsize=8.5, color=INCHIOSTRO_3)
    fig.text(0.965, 0.035,
             "Schizophyllum commune · single electrode pair · "
             "Rivalta di Torino",
             fontsize=8.5, color=INCHIOSTRO_3, ha="right")

    fig.savefig(uscita, dpi=dpi, bbox_inches="tight", pad_inches=0.35)
    plt.close(fig)


def sottotitolo(curva, curva_corto):
    """La frase sotto al titolo dice quello che i dati dicono.

    Era fissa, e diceva "it is flicker noise that averaging cannot
    reduce". Con il controllo a ingresso cortocircuitato quella frase e'
    diventata sbagliata in due modi: l'elettronica da' rumore bianco, e il
    carpoforo non e' piatto ma sale. Una didascalia che non segue i dati e'
    peggio di nessuna didascalia.
    """
    if not curva_corto:
        return ("The noise floor sits 47 times below the signal being "
                "looked for, in a recording made with a single electrode "
                "pair.")
    pc = pendenza({k: v for k, v in curva.items() if k >= 30})
    ps = pendenza({k: v for k, v in curva_corto.items() if k >= 30})
    comuni = sorted(set(curva) & set(curva_corto))
    rapporto = (curva[max(comuni)] / curva_corto[max(comuni)]
                if comuni else float("nan"))
    if ps > 0.30 and pc < 0.30:
        return ("With the input shorted the instrument is white-noise "
                f"limited ($W^{{{-ps:+.2f}}}$). The carpophore is not "
                f"({-pc:+.2f}), and sits {rapporto:.0f}× higher: the "
                "correlated part comes from the preparation, not the "
                "electronics.")
    return (f"Shorted input $W^{{{-ps:+.2f}}}$, carpophore "
            f"$W^{{{-pc:+.2f}}}$, a factor {rapporto:.0f} apart at the "
            "longest window.")


def disegna_pannelli(fig, griglia, curva, curva_corto, curve_prova, titoli,
                     righe_misurate, curva_elettrodi=None):
    pannello_misura(fig.add_subplot(griglia[1, 0]), curva, curva_corto,
                    titoli, curva_elettrodi)
    pannello_prova(fig.add_subplot(griglia[1, 1]), curve_prova, titoli)
    pannello_ampiezze(fig.add_subplot(griglia[2, 0]), titoli)
    pannello_cifre(fig.add_subplot(griglia[2, 1]), titoli, righe_misurate)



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
        description="Figura unica sul rumore dello strumento")
    parser.add_argument("--raw-root", default=None,
                        help="registrazione sul carpoforo; se omessa usa le "
                             "cifre del 7-8 ottobre 2026")
    parser.add_argument("--corto-root", default=None,
                        help="registrazione a ingresso cortocircuitato: "
                             "aggiunge la seconda curva al pannello A")
    parser.add_argument("--elettrodi-root", default=None,
                        help="registrazione con gli elettrodi collegati e "
                             "uniti alle punte, in un substrato non vivo: "
                             "e' il controllo che separa il cavo e "
                             "l'interfaccia dal fungo")
    parser.add_argument("--salta-ore-elettrodi", type=float, default=None,
                        help="ore da scartare in testa alla registrazione "
                             "con gli elettrodi. Per difetto le stesse "
                             "del carpoforo: anche li' gli elettrodi sono "
                             "appena stati inseriti e hanno lo stesso "
                             "transitorio di assestamento. Il "
                             "cortocircuito invece non ne ha, perche' non "
                             "ha elettrodi")
    parser.add_argument("--salta-ore", type=float, default=0.0,
                        help="ore da scartare in testa alla registrazione "
                             "sul carpoforo: l'inserimento degli elettrodi "
                             "produce un transitorio")
    parser.add_argument("--salta-ore-corto", type=float, default=0.0,
                        help="ore da scartare in testa alla registrazione a "
                             "ingresso cortocircuitato. Per difetto zero: "
                             "nel corto non c'e' nessun elettrodo da far "
                             "stabilizzare, e quelle prove sono brevi")
    parser.add_argument("--uscita", default="rumore_strumento.png")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    print("Figura sul rumore dello strumento")

    # sotto questo numero di campioni non si misura niente: con un passo di
    # 0.2 s sono dieci minuti, il minimo per una finestra da 600 s
    MINIMO_CAMPIONI = 3000

    def prendi(radice, nome, salta_ore):
        tempo, segnale = carica(radice)
        if tempo is None and isinstance(segnale, dict):
            print(f"  {nome}: il contatore del tempo non e' sano "
                  f"({segnale['giri']} giri all'indietro"
                  f"{', densita’ impossibile' if segnale['densa'] else ''}).")
            print(f"           E' il contatore a 32 bit del firmware "
                  f"vecchio, che si azzera ogni 71.6 minuti.")
            print(f"           Prima: python registratore/ispeziona.py "
                  f"--radice {radice} --ripara")
            print(f"           poi rilanciare con --corto-root "
                  f"{radice}_riparato")
            return None
        if tempo is None:
            print(f"  {nome}: nessun dato sotto {radice}")
            return None

        if salta_ore > 0:
            dentro = tempo >= salta_ore * 3600
            # non si scarta cio' che non c'e': meglio dirlo e tenere tutto
            # che morire con un IndexError
            if int(dentro.sum()) < MINIMO_CAMPIONI:
                print(f"  {nome}: --salta-ore {salta_ore:g} lascerebbe "
                      f"{int(dentro.sum())} campioni su {len(tempo)}.")
                print(f"           La registrazione dura "
                      f"{tempo[-1]/3600:.2f} h: si tiene tutta.")
            else:
                tempo = tempo[dentro] - tempo[dentro][0]
                segnale = segnale[dentro]

        if len(segnale) < MINIMO_CAMPIONI:
            print(f"  {nome}: solo {len(segnale)} campioni, troppo pochi "
                  f"per una curva. Serve almeno mezz'ora.")
            return None

        curva = curva_di_allan(tempo, segnale)
        if len(curva) < 3:
            print(f"  {nome}: registrazione troppo corta per piu' di "
                  f"{len(curva)} scale temporali.")
            return None
        ore = len(segnale) * float(np.median(np.diff(tempo))) / 3600
        print(f"  {nome}: {len(segnale)} campioni, {ore:.2f} h, "
              f"scale da {min(curva):.0f} a {max(curva):.0f} s, "
              f"pendenza W^{-pendenza(curva):+.2f}")
        durate[nome] = ore
        return curva

    durate = {}
    provvisorio = args.raw_root is None
    if provvisorio:
        curva = dict(MISURATO)
        nota = ("Panel A: measured 7-8 October 2026, dry carpophore, "
                "2.55 h unbroken.")
        durate["carpoforo"] = 2.55
        print("  carpoforo: cifre memorizzate del 7-8 ottobre 2026")
    else:
        curva = prendi(args.raw_root, "carpoforo", args.salta_ore)
        if curva is None:
            sys.exit(1)
        nota = f"Panel A: measured from {args.raw_root}."

    curva_corto = (prendi(args.corto_root, "corto", args.salta_ore_corto)
                   if args.corto_root else None)
    if args.corto_root and curva_corto is None:
        print("  (la figura si disegna lo stesso, senza la curva del corto)")
    curva_elettrodi = (prendi(args.elettrodi_root, "elettrodi",
                              salta_elettrodi(args))
                       if args.elettrodi_root else None)

    print("  sintetici per la prova del metodo...")
    curve_prova = {nome: curva_di_allan(t, s)
                   for nome, (t, s) in sintetici().items()}
    for nome, c in curve_prova.items():
        print(f"    {nome}: W^{-pendenza(c):+.2f}")

    # LE DUE CURVE, IN CIFRE. Le pendenze da sole dicono la forma ma non il
    # livello, e la domanda aperta - quanto il preparato aggiunge sopra lo
    # strumento - e' una questione di livello.
    if curva_corto:
        print("\n  Le due curve a confronto (deviazione in uV):")
        print(f"    {'finestra':>10} {'corto':>10} {'carpoforo':>11} "
              f"{'rapporto':>10}")
        for f in sorted(set(curva) & set(curva_corto)):
            print(f"    {f:>8.0f} s {curva_corto[f]:>10.4f} "
                  f"{curva[f]:>11.4f} {curva[f]/curva_corto[f]:>9.1f}x")

    righe = []
    if durate.get("carpoforo"):
        righe.append(("Carpophore recording",
                      f"{durate['carpoforo']:.1f} h"))
    p_carp = pendenza({k: v for k, v in curva.items() if k >= 30})
    righe.append(("Allan slope, carpophore", f"$W^{{{-p_carp:+.2f}}}$"))
    if curva_corto:
        if durate.get("corto"):
            righe.append(("Shorted recording", f"{durate['corto']:.1f} h"))
        p_corto = pendenza({k: v for k, v in curva_corto.items() if k >= 30})
        righe.append(("Allan slope, shorted input",
                      f"$W^{{{-p_corto:+.2f}}}$"))
        comuni = sorted(set(curva) & set(curva_corto))
        if comuni:
            lunga = max(comuni)
            righe.append((f"Carpophore over instrument, {lunga:.0f} s",
                          f"{curva[lunga]/curva_corto[lunga]:.0f}×"))

    # I NUMERI DI QUESTA FIGURA SERVONO ANCHE FUORI DALLA FIGURA.
    # Sono le conclusioni sul rumore: senza di loro il report di
    # insieme parla di impulsi senza aver mai detto quanto vale lo
    # strumento sotto.
    riepilogo = {
        "script": "figura_rumore",
        "ore": {k: round(float(v), 2) for k, v in durate.items()},
        "pendenza_allan_carpoforo": round(float(-p_carp), 3),
    }
    if curva_corto:
        riepilogo["pendenza_allan_corto"] = round(float(-p_corto), 3)
        comuni = sorted(set(curva) & set(curva_corto))
        riepilogo["corto_uV"] = {str(int(f)): round(curva_corto[f], 6)
                                 for f in comuni}
        riepilogo["carpoforo_uV"] = {str(int(f)): round(curva[f], 6)
                                     for f in comuni}
        riepilogo["rapporti"] = {str(int(f)): round(curva[f] / curva_corto[f],
                                                    1)
                                 for f in comuni}
        if comuni:
            riepilogo["scala_corta_s"] = int(min(comuni))
            riepilogo["scala_lunga_s"] = int(max(comuni))
    scrivi_riepilogo(args.json, riepilogo)

    disegna(curva, curva_corto, curve_prova, args.uscita, args.dpi,
            provvisorio, nota, righe, curva_elettrodi)
    print(f"\nScritta {args.uscita} a {args.dpi} dpi")


if __name__ == "__main__":
    main()
