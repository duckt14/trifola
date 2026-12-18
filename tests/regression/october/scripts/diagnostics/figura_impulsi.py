#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""La forma degli impulsi: carpoforo contro cotone.

E' la figura che mancava. Finora gli impulsi li abbiamo contati, misurati
e confrontati con dei numeri; non li abbiamo mai GUARDATI. E la
differenza che li separa - il verso - e' una cosa che si vede a occhio in
un istante, mentre in una tabella richiede di leggere due percentuali e
un valore di p.

  A  i singoli impulsi del carpoforo, allineati e sovrapposti
  B  gli stessi del cotone, sulla STESSA scala verticale
  C  le due forme mediane, una sopra l'altra
  D  la quota di impulsi positivi, con l'intervallo di confidenza

TRE REGOLE PERCHE' IL CONFRONTO SIA ONESTO.

1. Non si normalizza il segno. Ribaltare gli impulsi negativi per
   "sovrapporli meglio" cancellerebbe esattamente il risultato.

2. Si confrontano solo impulsi della STESSA AMPIEZZA. Quelli del cotone
   sono mediamente piu' grandi (20.2 contro 11.1 uV), e una differenza di
   forma potrebbe essere solo un effetto dell'ampiezza. La fascia comune
   viene calcolata dai dati e scritta nel titolo del pannello.

3. Si disegna lo stesso NUMERO di impulsi da entrambe le parti. Il cotone
   ne ha dieci volte tanti: un pannello con 93 tracce e uno con 14
   sembrerebbero diversi anche se contenessero la stessa cosa, perche'
   piu' tracce fanno una macchia piu' scura. Si sorteggia dal gruppo piu'
   numeroso tanti impulsi quanti ne ha quello piu' piccolo, con un seme
   dichiarato.

Uso:
    python diagnostics/figura_impulsi.py --raw-root raw_data \\
        --elettrodi-root raw_data_elettrodi --corto-root raw_data_corto \\
        --salta-ore 1 --dpi 300
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figura_rumore import (  # noqa: E402
    BLU, ARANCIO, ACQUA, FONDO, INCHIOSTRO, INCHIOSTRO_2, INCHIOSTRO_3,
    GRIGLIA, carica, imposta_tipografia, stile_assi,
)
from anomalie import trova_impulsi, BASE_S, DURATA_IMPULSO_S  # noqa: E402

FINESTRA_S = 8.0        # quanto si mostra prima e dopo il picco
BASE_DA_S = 8.0         # la linea di base si misura da qui...
BASE_A_S = 2.0          # ...a qui, prima del picco
SEME = 20261012


# ------------------------------------------------------------ ESTRAZIONE --
def estrai_forme(tempo, segnale, impulsi, banda=None):
    """Ritaglia ogni impulso attorno al suo picco, riportato a zero.

    La linea di base e' la mediana del tratto che PRECEDE l'impulso, non
    di tutto il ritaglio: includere anche il dopo sposterebbe lo zero
    verso l'impulso stesso e ne accorcerebbe l'ampiezza apparente.
    """
    passo = float(np.median(np.diff(tempo)))
    mezza = int(FINESTRA_S / passo)
    da = int(BASE_DA_S / passo)
    a = int(BASE_A_S / passo)
    offset = (np.arange(-mezza, mezza + 1)) * passo

    forme = []
    for d in impulsi:
        if banda is not None:
            lo, hi = banda
            if not (lo <= abs(d["ampiezza"]) <= hi):
                continue
        i = d["indice"]
        if i - mezza < 0 or i + mezza + 1 > len(segnale):
            continue
        pezzo = segnale[i - mezza:i + mezza + 1].astype(float)
        base = np.median(segnale[i - da:i - a])
        forme.append(pezzo - base)
    return offset, np.array(forme) if forme else np.empty((0, 0))


def banda_comune(ia, ib, quota=0.8):
    aa = np.array([abs(d["ampiezza"]) for d in ia])
    ab = np.array([abs(d["ampiezza"]) for d in ib])
    if not len(aa) or not len(ab):
        return None
    lo = max(aa.min(), ab.min())
    hi = min(np.quantile(aa, quota), np.quantile(ab, quota))
    return (lo, hi) if hi > lo else None


def pareggia(forme_a, forme_b, seme=SEME):
    """Stesso numero di tracce da entrambe le parti."""
    n = min(len(forme_a), len(forme_b))
    rng = np.random.default_rng(seme)
    def scegli(f):
        if len(f) <= n:
            return f
        return f[rng.choice(len(f), n, replace=False)]
    return scegli(forme_a), scegli(forme_b), n


# ------------------------------------------------------------- PANNELLI --
def pannello_forme(ax, offset, forme, colore, titolo, titoli, limiti):
    ax.set_title(titolo, loc="left", fontsize=11, fontweight="semibold",
                 fontfamily=titoli, color=INCHIOSTRO, pad=10)
    if not len(forme):
        ax.axis("off")
        return
    for f in forme:
        ax.plot(offset, f, color=colore, lw=0.8, alpha=0.35, zorder=3)
    mediana = np.median(forme, axis=0)
    ax.plot(offset, mediana, color=colore, lw=2.6, zorder=5,
            solid_capstyle="round")
    ax.axhline(0, color=INCHIOSTRO_3, lw=0.8, ls=(0, (4, 3)), zorder=2)
    ax.set_xlabel("Time from peak  (s)")
    ax.set_ylabel("Potential  (µV)")
    stile_assi(ax)
    ax.set_ylim(*limiti)
    ax.set_xlim(offset[0], offset[-1])
    ax.annotate(f"{len(forme)} pulses", xy=(0.03, 0.94),
                xycoords="axes fraction", va="top", fontsize=9,
                color=INCHIOSTRO_2, fontweight="medium")


def pannello_mediane(ax, offset, mediane, titoli, limiti):
    ax.set_title("C   The two median shapes, side by side",
                 loc="left", fontsize=11, fontweight="semibold",
                 fontfamily=titoli, color=INCHIOSTRO, pad=10)
    for nome, (m, colore) in mediane.items():
        ax.plot(offset, m, color=colore, lw=2.6, zorder=4,
                solid_capstyle="round")
        # l'etichetta va sull'estremo della propria curva, non a una
        # posizione fissa: a destra le due mediane tornano entrambe a
        # zero e le due scritte finivano una sull'altra
        k = int(np.argmax(np.abs(m)))
        verso = 1 if m[k] >= 0 else -1
        ax.annotate(nome, xy=(offset[k], m[k]),
                    xytext=(10, 6 * verso), textcoords="offset points",
                    ha="left", va="bottom" if verso > 0 else "top",
                    fontsize=9.5, color=INCHIOSTRO_2,
                    fontweight="medium")
    ax.axhline(0, color=INCHIOSTRO_3, lw=0.8, ls=(0, (4, 3)), zorder=2)
    ax.set_xlabel("Time from peak  (s)")
    ax.set_ylabel("Potential  (µV)")
    stile_assi(ax)
    ax.set_ylim(*limiti)
    ax.set_xlim(offset[0], offset[-1])


def pannello_polarita(ax, quote, titoli):
    ax.set_title("D   Share of positive pulses", loc="left", fontsize=11,
                 fontweight="semibold", fontfamily=titoli,
                 color=INCHIOSTRO, pad=10)
    from scipy.stats import binomtest
    nomi = list(quote)
    y = np.arange(len(nomi))[::-1]
    for yi, nome in zip(y, nomi):
        k, tot, colore = quote[nome]
        if tot == 0:
            continue
        b = binomtest(k, tot, 0.5)
        lo, hi = b.proportion_ci(0.95)
        ax.plot([100 * lo, 100 * hi], [yi, yi], color=colore, lw=2.2,
                solid_capstyle="round", zorder=3)
        ax.plot([100 * k / tot], [yi], "o", color=colore, ms=10,
                mec=FONDO, mew=1.8, zorder=4)
        ax.annotate(f"{100*k/tot:.0f}%   ({k} of {tot})",
                    xy=(100 * hi, yi), xytext=(10, 0),
                    textcoords="offset points", va="center", fontsize=9.5,
                    color=INCHIOSTRO, fontweight="semibold")
    ax.axvline(50, color=INCHIOSTRO_3, lw=0.9, ls=(0, (4, 3)), zorder=2)
    ax.annotate("symmetric", xy=(50, y[0] + 0.45), xytext=(0, 4),
                textcoords="offset points", ha="center", fontsize=8.5,
                color=INCHIOSTRO_3)
    ax.set_yticks(y)
    ax.set_yticklabels(nomi, fontsize=9.3, color=INCHIOSTRO_2)
    ax.set_xlim(-4, 128)
    ax.set_ylim(-0.7, len(nomi) - 0.2)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Positive pulses  (%, with 95% interval)")
    stile_assi(ax, asse_y=False)
    ax.spines["left"].set_visible(False)
    ax.grid(False, axis="y")


# --------------------------------------------------------------- FIGURA --
def disegna(dati, uscita, dpi, banda, nota):
    famiglia, titoli = imposta_tipografia()
    fig = plt.figure(figsize=(16.0, 10.0))
    griglia = GridSpec(3, 2, figure=fig, height_ratios=[0.13, 1.0, 1.0],
                       hspace=0.46, wspace=0.24,
                       left=0.055, right=0.965, top=0.95, bottom=0.135)

    carpo = dati["Carpophore"]
    cotone = dati.get("Electrodes")
    fa, fb, n = pareggia(carpo["forme"],
                         cotone["forme"] if cotone else np.empty((0, 0)))

    tutte = [f for f in list(fa) + list(fb)]
    alto = max(np.percentile(np.abs(np.concatenate(tutte)), 99.5), 1.0) \
        if tutte else 1.0
    limiti = (-1.2 * alto, 1.2 * alto)

    fig.text(0.055, 0.975, "The shape of the pulses",
             fontsize=20, fontweight="semibold", fontfamily=titoli,
             color=INCHIOSTRO, va="top")
    fig.text(0.055, 0.935, sottotitolo(fa, fb, banda),
             fontsize=12, color=INCHIOSTRO_2, va="top")

    pannello_forme(fig.add_subplot(griglia[1, 0]), carpo["offset"], fa, BLU,
                   "A   Carpophore", titoli, limiti)
    if cotone:
        pannello_forme(fig.add_subplot(griglia[1, 1]), cotone["offset"],
                       fb, ACQUA, "B   Electrodes in wet cotton", titoli,
                       limiti)
        mediane = {"carpophore": (np.median(fa, axis=0), BLU),
                   "cotton": (np.median(fb, axis=0), ACQUA)}
        pannello_mediane(fig.add_subplot(griglia[2, 0]), carpo["offset"],
                         mediane, titoli, limiti)

    quote = {}
    for nome, colore in (("Carpophore", BLU), ("Electrodes", ACQUA),
                         ("Shorted input", ARANCIO)):
        if nome in dati:
            d = dati[nome]
            quote[nome] = (d["positivi"], d["totali"], colore)
    if quote:
        pannello_polarita(fig.add_subplot(griglia[2, 1]), quote, titoli)

    fig.text(0.055, 0.052, nota, fontsize=8.5, color=INCHIOSTRO_3,
             va="top", linespacing=1.6)
    fig.text(0.965, 0.052,
             "Schizophyllum commune · HAUSTORIUM32 Mini Node · "
             "Rivalta di Torino",
             fontsize=8.5, color=INCHIOSTRO_3, ha="right")

    fig.savefig(uscita, dpi=dpi, bbox_inches="tight", pad_inches=0.35)
    plt.close(fig)


def sottotitolo(fa, fb, banda):
    if not len(fa) or not len(fb):
        return "Isolated pulses, aligned on their peak."
    ma = float(np.median([f[len(f) // 2] for f in fa]))
    mb = float(np.median([f[len(f) // 2] for f in fb]))
    return (f"At matched amplitude the carpophore's pulses go up "
            f"({ma:+.1f} µV median) and the cotton's go down "
            f"({mb:+.1f} µV): they are not the same thing.")


def main():
    parser = argparse.ArgumentParser(
        description="La forma degli impulsi, a confronto")
    parser.add_argument("--raw-root", required=True)
    parser.add_argument("--elettrodi-root", default=None)
    parser.add_argument("--corto-root", default=None)
    parser.add_argument("--salta-ore", type=float, default=0.0)
    parser.add_argument("--uscita", default="forma_impulsi.png")
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()

    print("Figura: la forma degli impulsi")
    grezzi = {}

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
        trovati, _, _ = trova_impulsi(tempo, segnale, locale=True)
        brevi = [d for d in trovati if d["durata_s"] <= DURATA_IMPULSO_S]
        grezzi[nome] = {"tempo": tempo, "segnale": segnale,
                        "impulsi": brevi}
        print(f"  {nome}: {tempo[-1]/3600:.2f} h, {len(brevi)} impulsi")

    prendi(args.raw_root, "Carpophore", args.salta_ore)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Electrodes", args.salta_ore)
    if args.corto_root:
        prendi(args.corto_root, "Shorted input", 0.0)
    if "Carpophore" not in grezzi:
        sys.exit(1)

    banda = None
    if "Electrodes" in grezzi:
        banda = banda_comune(grezzi["Carpophore"]["impulsi"],
                             grezzi["Electrodes"]["impulsi"])
        if banda:
            print(f"  fascia di ampiezza comune: {banda[0]:.2f} - "
                  f"{banda[1]:.2f} uV")

    dati = {}
    for nome, g in grezzi.items():
        # la polarita' si conta su TUTTI gli impulsi, la forma si disegna
        # solo su quelli della fascia comune: sono due domande diverse
        positivi = sum(1 for d in g["impulsi"] if d["ampiezza"] > 0)
        offset, forme = estrai_forme(g["tempo"], g["segnale"],
                                     g["impulsi"], banda)
        dati[nome] = {"offset": offset, "forme": forme,
                      "positivi": positivi, "totali": len(g["impulsi"])}
        print(f"  {nome}: {len(forme)} forme nella fascia, "
              f"{positivi}/{len(g['impulsi'])} positivi")

    # il piede va spezzato in righe corte: una riga sola lunga quanto la
    # figura si legge male e sbordava sotto il pannello C
    righe = ["Pulses aligned on their peak and brought to zero on the "
             "median of the preceding eight seconds.",
             "Panels A and B share a vertical scale and show the same "
             "number of traces, drawn from the larger group with a fixed "
             "seed.",
             "The sign is not normalised: it is the result."]
    if banda:
        righe.insert(0, f"Panels A, B and C: only pulses between "
                        f"{banda[0]:.1f} and {banda[1]:.1f} µV, the band "
                        f"where both populations live. Panel D counts "
                        f"them all.")
    nota = "\n".join(righe)
    disegna(dati, args.uscita, args.dpi, banda, nota)
    print(f"\nScritta {args.uscita} a {args.dpi} dpi")


if __name__ == "__main__":
    main()
