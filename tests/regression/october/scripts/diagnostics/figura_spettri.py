#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Spettri e stabilita': la stessa misura vista in frequenza, e nel tempo.

  A  densita' spettrale di ampiezza delle due registrazioni
  B  la pendenza di Allan calcolata ora per ora, con la dispersione che
     la stima ha gia' di suo
  C  il livello ora per ora: il preparato e' stazionario o cambia?
  D  di quanto il preparato supera lo strumento, scala per scala

PERCHE' LO SPETTRO, SE ABBIAMO GIA' IL DIAGRAMMA DI ALLAN.
Sono la stessa informazione vista da due lati, e proprio per questo il
confronto vale: se la pendenza letta in frequenza e quella letta nel
tempo non concordano, una delle due misure e' sbagliata. Lo spettro in
piu' mostra la FREQUENZA DI INCROCIO, cioe' dove il preparato emerge
sopra lo strumento, che il diagramma di Allan non dice.

Si disegna la densita' di AMPIEZZA (uV/sqrt(Hz)) e non di potenza: e'
l'unita' in cui i costruttori dichiarano il rumore, quindi il dato si
puo' confrontare con il datasheet invece che solo con se stesso.

PERCHE' IL PANNELLO B PORTA UNA BANDA GRIGIA.
La pendenza misurata su un'ora sola e' rumorosa di suo: anche un
processo perfettamente stazionario darebbe ore diverse fra loro. Senza
sapere di quanto, la dispersione osservata non si puo' interpretare. La
banda e' la dispersione che la stima produce su un sintetico STAZIONARIO
della stessa lunghezza e con la stessa pendenza media: le ore vere che
restano dentro la banda non dimostrano nessun cambiamento di stato,
quelle che escono si'.

Uso:
    python diagnostics/figura_spettri.py --raw-root raw_data \\
        --corto-root raw_data_corto
"""

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import signal as sig

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, NullFormatter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402
from figura_rumore import (  # noqa: E402
    BLU, ARANCIO, ACQUA, FONDO, INCHIOSTRO, INCHIOSTRO_2, INCHIOSTRO_3, GRIGLIA,
    SCALE, carica, curva_di_allan, pendenza, imposta_tipografia,
    stile_assi, limiti_log, riferimento, titolo_e_nota,
)

ORA = 3600.0
SORTEGGI_BANDA = 40


# ------------------------------------------------------------ CALCOLO ----
def spettro(tempo, segnale, segmenti=11):
    """Densita' spettrale di ampiezza, in uV/sqrt(Hz).

    La lunghezza del segmento decide la frequenza piu' bassa visibile:
    con undici segmenti su dieci ore si arriva attorno a 3e-4 Hz, cioe'
    a periodi di quasi un'ora, con una media su undici tratti che rende
    la curva leggibile invece che un pettine.
    """
    passo = float(np.median(np.diff(tempo)))
    fs = 1.0 / passo
    nperseg = int(len(segnale) / segmenti)
    nperseg = max(256, 2 ** int(np.floor(np.log2(nperseg))))
    f, p = sig.welch(segnale - np.mean(segnale), fs=fs, nperseg=nperseg,
                     noverlap=nperseg // 2, window="hann",
                     detrend="constant")
    buone = f > 0
    return f[buone], np.sqrt(p[buone])


def pendenza_spettrale(f, asd, f_min=1e-3, f_max=0.5):
    dentro = (f >= f_min) & (f <= f_max) & (asd > 0)
    if dentro.sum() < 5:
        return float("nan")
    return float(np.polyfit(np.log(f[dentro]), np.log(asd[dentro]), 1)[0])


def per_ora(tempo, segnale, durata=ORA):
    """Pendenza di Allan e livello, un valore per ogni ora."""
    passo = float(np.median(np.diff(tempo)))
    larghezza = int(durata / passo)
    fuori = []
    for i in range(0, len(segnale) - larghezza + 1, larghezza):
        t = tempo[i:i + larghezza]
        s = segnale[i:i + larghezza]
        curva = curva_di_allan(t, s)
        lunghe = {k: v for k, v in curva.items() if k >= 30}
        if len(lunghe) < 3:
            continue
        fuori.append({
            "ora": tempo[i] / ORA,
            "pendenza": -pendenza(lunghe),
            "livello_60": curva.get(60.0, np.nan),
            "livello_300": curva.get(300.0, np.nan),
        })
    return fuori


def banda_di_stima(pendenza_media, n_ore, durata=ORA, fs=4.99, seme=5):
    """Quanto oscilla la pendenza su un processo STAZIONARIO.

    Si costruisce un rumore con la pendenza media osservata, lo si taglia
    in ore e si misura la dispersione fra ore. E' il fondo contro cui
    leggere la dispersione vera: senza, non si distingue un preparato che
    cambia stato da una stima rumorosa.
    """
    rng = np.random.default_rng(seme)
    n = int(durata * fs * max(2, n_ore))
    # un rumore con la pendenza voluta si ottiene filtrando rumore bianco
    # nel dominio della frequenza
    bianco = rng.normal(0, 1, n)
    spettro_b = np.fft.rfft(bianco)
    f = np.fft.rfftfreq(n, d=1.0 / fs)
    f[0] = f[1] if len(f) > 1 else 1.0
    # pendenza di Allan alfa  ->  esponente spettrale circa -(1 + 2*alfa)
    esponente = -(1.0 + 2.0 * pendenza_media) / 2.0
    sagoma = f ** esponente
    sagoma[0] = 0.0
    s = np.fft.irfft(spettro_b * sagoma, n=n)
    s = s / np.std(s)
    t = np.arange(n) / fs
    valori = [d["pendenza"] for d in per_ora(t, s, durata)]
    if len(valori) < 3:
        return float("nan"), float("nan")
    return float(np.mean(valori)), float(np.std(valori))


# ----------------------------------------------------------- PANNELLI ----
def pannello_spettro(ax, spettri, titoli):
    nota_a = []

    # UNA LEGENDA, NON ETICHETTE A FINE CURVA.
    # Le etichette poggiavano sull'ultimo punto di ciascuno spettro, che
    # cade dove il filtro antialiasing sta facendo crollare tutte e tre
    # le curve: le altezze finali non sono rappresentative, i tre nomi
    # finivano a distanze irregolari e vicini fra loro. Sopra il riquadro
    # stanno allineati e non toccano niente.
    tutti = []
    for nome, (f, asd, colore) in spettri.items():
        ax.plot(f, asd, color=colore, lw=1.4, zorder=3, label=nome)
        tutti += list(asd)

    # LEGENDA E DIDASCALIA SU DUE RIGHE DIVERSE.
    # Stavano tutte e due appena sopra il riquadro, una a sinistra e una
    # a destra: la didascalia e' lunga una riga intera e arrivava sotto
    # la legenda, con le parole sovrapposte. L'altezza di una riga si
    # calcola dall'altezza vera del riquadro, cosi' la spaziatura resta
    # giusta anche se la figura cambia dimensione.
    altezza_pt = (ax.get_position().height
                  * ax.figure.get_figheight() * 72.0)
    riga = 13.0 / max(altezza_pt, 1.0)
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.012 + riga),
              ncol=len(spettri), fontsize=8.5, labelcolor=INCHIOSTRO_2,
              frameon=False, borderaxespad=0.0, handlelength=1.5,
              columnspacing=1.6)

    # RETTE DI RIFERIMENTO NELLA FASCIA DAVVERO VUOTA.
    # In densita' di ampiezza il rumore bianco e' piatto, il flicker
    # scende come f^-1/2, il cammino casuale come f^-1. Dove mettere i
    # segmenti non si decide a occhio: prima erano ancorati alla curva
    # del carpoforo e finivano addosso a quella del cortocircuito. Qui
    # si misura il massimo di TUTTE le curve nel tratto scelto e i
    # segmenti si posano sopra quel massimo, con un margine. Se le curve
    # cambiano, i segmenti si spostano da soli.
    fs_tutte = [f for f, _, _ in spettri.values() if len(f) > 2]
    if fs_tutte:
        f_min = max(float(f[1]) for f in fs_tutte)
        f_max = min(float(f[-1]) for f in fs_tutte)
        passo = 4.0                       # lunghezza del segmento, in x
        l_min, l_max = np.log10(f_min), np.log10(f_max)
        x_fine = 10.0 ** (l_min + 0.72 * (l_max - l_min))
        x_inizio = x_fine / passo

        massimo = 0.0
        for f, asd, _ in spettri.values():
            dentro = (np.asarray(f) >= x_inizio) & (np.asarray(f) <= x_fine)
            if dentro.any():
                massimo = max(massimo, float(np.max(np.asarray(asd)[dentro])))

        if massimo > 0:
            base = massimo * 1.9          # il punto piu' basso dei segmenti
            # y0 scelto perche' la FINE del segmento cada su `base`:
            # il segmento intero resta cosi' sopra ogni curva.
            riferimento(ax, x_inizio, base * passo ** 0.5, 0.5,
                        "$1/f$  (flicker)", dx=passo)
            riferimento(ax, x_inizio, base * 2.8 * passo, 1.0,
                        "$1/f^{2}$", dx=passo)
            tutti.append(base * 2.8 * passo)

    ax.set_xscale("log")
    ax.set_yscale("log")

    ax.set_xlabel("Frequency  (Hz)")
    ax.set_ylabel("Amplitude spectral density  (µV/$\\sqrt{\\mathrm{Hz}}$)")
    stile_assi(ax)
    limiti_log(ax, tutti, margine=2.0, margine_alto=2.2)

    # L'INCROCIO VA CERCATO SOTTO IL FILTRO ANTIALIASING.
    # Vicino a Nyquist il filtro SINC4 fa crollare TUTTE le curve, quindi
    # li' si incrociano sempre, qualunque cosa contengano. La versione
    # precedente annunciava "the two meet at 2.49 Hz", che e' esattamente
    # la frequenza di Nyquist: non un incrocio, il bordo della banda.
    # Si guarda percio' solo sotto il 40% di Nyquist, dove il filtro non
    # e' ancora intervenuto.
    corto = spettri.get("Shorted input")
    carpo = spettri.get("Carpophore")
    if corto is not None and carpo is not None:
        f1, a1, _ = carpo
        f2, a2, _ = corto
        n = min(len(f1), len(f2))
        utile = f1[:n] < 0.4 * f1[n - 1]
        if utile.sum() > 10:
            rapporto = (a1[:n] / a2[:n])[utile]
            fu = f1[:n][utile]
            sotto = np.flatnonzero(rapporto <= 1)
            if len(sotto):
                ax.axvline(fu[sotto[0]], color=INCHIOSTRO_3, lw=0.9,
                           ls=(0, (2, 3)), zorder=2)
                nota_a.append(f"The two meet at "
                              f"{fu[sotto[0]]:.2f} Hz.")
            else:
                nota_a.append(f"The carpophore stays above the instrument "
                              f"across the whole measured band "
                              f"({rapporto.min():.0f}\u00d7 at the closest "
                              f"point).")

    titolo_e_nota(ax, "A   Amplitude spectral density",
                  " ".join(nota_a), titoli, spazio=16)


def pannello_stabilita(ax, ore, banda, titoli, riferimento_vecchio=None):
    if not ore:
        titolo_e_nota(ax, "B   Allan slope, hour by hour", "", titoli)
        ax.axis("off")
        return

    x = np.array([d["ora"] for d in ore])
    y = np.array([d["pendenza"] for d in ore])
    media = float(np.mean(y))

    # LA BANDA E' A DUE SCARTI, NON A UNO.
    # Con una banda a un solo scarto circa un terzo dei punti ne esce per
    # pura statistica, e la riga "4 fuori su 10" si leggeva come un
    # allarme mentre era il comportamento normale. A due scarti, un punto
    # fuori vuol dire qualcosa.
    larghezza = 2.0 * banda[1] if np.isfinite(banda[1]) else None
    if larghezza:
        ax.axhspan(media - larghezza, media + larghezza, color=BLU,
                   alpha=0.10, lw=0, zorder=1)
    ax.axhline(media, color=BLU, lw=1.2, zorder=2)
    ax.plot(x, y, "o", color=BLU, ms=8, mec=FONDO, mew=1.6, zorder=4)

    if riferimento_vecchio is not None:
        ax.axhline(riferimento_vecchio, color=ARANCIO, lw=1.2,
                   ls=(0, (4, 3)), zorder=2)
        ax.annotate(f"the 2.55 h recording: {riferimento_vecchio:+.2f}",
                    xy=(x[-1], riferimento_vecchio), xytext=(0, -14),
                    textcoords="offset points", ha="right", fontsize=8.5,
                    color=ARANCIO, fontweight="medium")

    fuori = int(np.sum(np.abs(y - media) > (larghezza or np.inf)))
    ax.set_xlabel("Hour of the recording")
    ax.set_ylabel("Allan slope  (exponent)")
    stile_assi(ax)
    nota = (f"Mean {media:+.2f}, spread {np.std(y):.2f} over {len(y)} "
            f"hours; {fuori} of {len(y)} outside the band.")
    if larghezza:
        nota += (f"\nShaded: \u00b1{larghezza:.2f}, twice the scatter a "
                 f"stationary process shows on its own.")
    titolo_e_nota(ax, "B   Allan slope, hour by hour", nota, titoli)


def pannello_livello(ax, ore, titoli):
    if not ore:
        titolo_e_nota(ax, "C   Level, hour by hour", "", titoli)
        ax.axis("off")
        return

    x = np.array([d["ora"] for d in ore])
    for chiave, colore, nome in (("livello_60", BLU, "60 s window"),
                                 ("livello_300", ARANCIO, "300 s window")):
        y = np.array([d[chiave] for d in ore])
        if not np.all(np.isfinite(y)):
            continue
        ax.plot(x, y, color=colore, lw=1.8, zorder=3)
        ax.plot(x, y, "o", color=colore, ms=6, mec=FONDO, mew=1.4, zorder=4)
        ax.annotate(nome, xy=(x[-1], y[-1]), xytext=(8, 0),
                    textcoords="offset points", va="center", fontsize=8.5,
                    color=INCHIOSTRO_2, fontweight="medium")

    ax.set_xlabel("Hour of the recording")
    ax.set_ylabel("Standard deviation  (µV)")
    stile_assi(ax)
    nota = ""
    y60 = np.array([d["livello_60"] for d in ore])
    if np.all(np.isfinite(y60)) and y60.min() > 0:
        nota = (f"60 s window, busiest hour / quietest hour: "
                f"{y60.max()/y60.min():.1f}×.")
    titolo_e_nota(ax, "C   Level, hour by hour", nota, titoli)
    ax.set_xlim(right=x[-1] + 0.18 * (x[-1] - x[0] + 1))


def pannello_rapporto(ax, curva, curva_corto, titoli):
    titolo_e_nota(ax, "D   How far the preparation sits above the "
                      "instrument",
                  "The instrument contributes less and less the longer "
                  "the averaging.", titoli)
    comuni = sorted(set(curva) & set(curva_corto))
    if not comuni:
        ax.axis("off")
        return
    x = np.array(comuni)
    y = np.array([curva[k] / curva_corto[k] for k in comuni])

    ax.plot(x, y, color=BLU, lw=2.0, zorder=3, solid_capstyle="round")
    ax.plot(x, y, "o", color=BLU, ms=7, mec=FONDO, mew=1.6, zorder=4)
    for xi, yi in zip(x, y):
        if xi in (x[0], x[-1]):
            ax.annotate(f"{yi:.0f}×", xy=(xi, yi), xytext=(0, 13),
                        textcoords="offset points", ha="center",
                        fontsize=9.5, color=INCHIOSTRO,
                        fontweight="semibold")

    ax.axhline(1.0, color=INCHIOSTRO_3, lw=0.9, ls=(0, (4, 3)), zorder=2)
    ax.annotate("equal", xy=(x[0], 1.0), xytext=(0, 6),
                textcoords="offset points", fontsize=8.5,
                color=INCHIOSTRO_3)

    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel("Carpophore / instrument")
    stile_assi(ax)
    ax.xaxis.set_major_locator(FixedLocator(list(SCALE)))
    ax.set_xticklabels([f"{int(s)}" for s in SCALE])
    ax.xaxis.set_minor_formatter(NullFormatter())
    limiti_log(ax, list(y) + [1.0], margine=2.0)



# ------------------------------------------------------------- FIGURA ----
def disegna(spettri, ore, banda, curva, curva_corto, uscita, dpi, nota,
            vecchio):
    famiglia, titoli = imposta_tipografia()
    fig = plt.figure(figsize=(16.0, 10.4))
    griglia = GridSpec(3, 2, figure=fig, height_ratios=[0.13, 1.0, 1.0],
                       hspace=0.46, wspace=0.26,
                       left=0.055, right=0.965, top=0.95, bottom=0.095)

    fig.text(0.055, 0.975, "Spectra and stability",
             fontsize=20, fontweight="semibold", fontfamily=titoli,
             color=INCHIOSTRO, va="top")
    fig.text(0.055, 0.933, sottotitolo(spettri, ore, banda),
             fontsize=12, color=INCHIOSTRO_2, va="top")

    pannello_spettro(fig.add_subplot(griglia[1, 0]), spettri, titoli)
    pannello_stabilita(fig.add_subplot(griglia[1, 1]), ore, banda, titoli,
                       vecchio)
    pannello_livello(fig.add_subplot(griglia[2, 0]), ore, titoli)
    if curva and curva_corto:
        pannello_rapporto(fig.add_subplot(griglia[2, 1]), curva,
                          curva_corto, titoli)

    fig.text(0.055, 0.032, nota, fontsize=8.5, color=INCHIOSTRO_3)
    fig.text(0.965, 0.032,
             "Schizophyllum commune · single electrode pair · "
             "Rivalta di Torino",
             fontsize=8.5, color=INCHIOSTRO_3, ha="right")

    fig.savefig(uscita, dpi=dpi, bbox_inches="tight", pad_inches=0.35)
    plt.close(fig)


def sottotitolo(spettri, ore, banda):
    pezzi = []
    if "Carpophore" in spettri:
        f, a, _ = spettri["Carpophore"]
        p = pendenza_spettrale(f, a)
        pezzi.append(f"The carpophore spectrum falls as $f^{{{p:+.2f}}}$")
        unisci = True
    if ore:
        y = np.array([d["pendenza"] for d in ore])
        larghezza = banda[1]
        if np.isfinite(larghezza):
            stabile = np.std(y) <= 1.5 * larghezza
            pezzi.append(
                f", and the hour-by-hour slope "
                f"({np.mean(y):+.2f} ± {np.std(y):.2f}) is "
                + ("no more scattered than the estimate itself, so the "
                   "preparation holds steady through the night"
                   if stabile else
                   "more scattered than the estimate alone explains, so "
                   "the preparation changes through the night"))
    return ((" ".join(pezzi) + "." if len(pezzi) > 1
             else pezzi[0] + ".") if pezzi
            else "Spectra of the two recordings.")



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
    parser = argparse.ArgumentParser(description="Spettri e stabilita'")
    parser.add_argument("--raw-root", required=True)
    parser.add_argument("--corto-root", default=None)
    parser.add_argument("--elettrodi-root", default=None,
                        help="registrazione con gli elettrodi collegati "
                             "e uniti alle punte in un substrato non vivo: "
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
    parser.add_argument("--salta-ore", type=float, default=0.0)
    parser.add_argument("--pendenza-vecchia", type=float, default=0.12,
                        help="pendenza della registrazione di 2.55 h, "
                             "segnata nel pannello B come confronto; "
                             "il segno e' quello del grafico (+0.12 vuol "
                             "dire W^-0.12)")
    parser.add_argument("--uscita", default="spettri_stabilita.png")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    print("Figura: spettri e stabilita'")
    spettri, curve = {}, {}

    def prendi(radice, nome, colore, salta):
        tempo, segnale = carica(radice)
        if tempo is None:
            motivo = (f"contatore non sano ({segnale['giri']} giri)"
                      if isinstance(segnale, dict) else "nessun dato")
            print(f"  {nome}: {motivo}")
            return None
        if salta > 0:
            dentro = tempo >= salta * 3600
            if int(dentro.sum()) > 1000:
                tempo = tempo[dentro] - tempo[dentro][0]
                segnale = segnale[dentro]
        f, asd = spettro(tempo, segnale)
        spettri[nome] = (f, asd, colore)
        curve[nome] = curva_di_allan(tempo, segnale)
        print(f"  {nome}: {len(segnale)} campioni, {tempo[-1]/3600:.2f} h, "
              f"spettro da {f[0]:.1e} a {f[-1]:.2f} Hz, "
              f"pendenza spettrale f^{pendenza_spettrale(f, asd):+.2f}")
        return tempo, segnale

    carpo = prendi(args.raw_root, "Carpophore", BLU, args.salta_ore)
    if carpo is None:
        sys.exit(1)
    if args.corto_root:
        prendi(args.corto_root, "Shorted input", ARANCIO, 0.0)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Electrodes", ACQUA,
               salta_elettrodi(args))

    print("  pendenza ora per ora...")
    ore = per_ora(*carpo)
    for d in ore:
        print(f"    ora {d['ora']:>5.1f}: pendenza {d['pendenza']:+.3f}, "
              f"livello(60 s) {d['livello_60']:.3f} uV")

    media_ore = (float(np.mean([d["pendenza"] for d in ore]))
                 if ore else 0.0)
    print("  dispersione che la stima ha di suo, su un sintetico "
          "stazionario...")
    banda = banda_di_stima(media_ore, max(2, len(ore)))
    print(f"    sintetico: pendenza {banda[0]:+.3f}, "
          f"dispersione fra ore {banda[1]:.3f}")
    if ore:
        vera = float(np.std([d["pendenza"] for d in ore]))
        print(f"    registrazione: pendenza {media_ore:+.3f}, "
              f"dispersione fra ore {vera:.3f}")
        print(f"    -> {'STAZIONARIA' if vera <= 1.5*banda[1] else 'CAMBIA'}")

    # il confronto nel tempo contro quello in frequenza: devono concordare
    f, a, _ = spettri["Carpophore"]
    p_spet = pendenza_spettrale(f, a)
    p_allan = -pendenza({k: v for k, v in curve["Carpophore"].items()
                         if k >= 30})
    atteso = -(1.0 + 2.0 * p_allan)
    print(f"\n  Controllo incrociato tempo/frequenza:")
    print(f"    pendenza di Allan {p_allan:+.2f} implica uno spettro di "
          f"potenza f^{atteso:+.2f}")
    print(f"    cioe' una densita' di ampiezza f^{atteso/2:+.2f}; "
          f"misurata f^{p_spet:+.2f}")

    scrivi_riepilogo(args.json, {
        "script": "figura_spettri",
        "pendenza_spettrale_carpoforo": round(float(p_spet), 3),
        "pendenza_allan_carpoforo": round(float(p_allan), 3),
        "pendenza_spettrale_attesa": round(float(atteso / 2), 3),
        "ore_analizzate": len(ore),
        "pendenza_media_fra_ore": round(float(media_ore), 3),
        "dispersione_fra_ore": (round(float(np.std(
            [d["pendenza"] for d in ore])), 3) if ore else None),
        "dispersione_attesa_dalla_stima": round(float(banda[1]), 3),
        "stazionaria": (bool(np.std([d["pendenza"] for d in ore])
                             <= 1.5 * banda[1]) if ore else None),
    })

    nota = (f"Spectra by Welch's method. Panel B: the band is the scatter "
            f"the slope estimate shows on a stationary synthetic of the "
            f"same length.")
    disegna(spettri, ore, banda, curve.get("Carpophore"),
            curve.get("Shorted input"), args.uscita, args.dpi, nota,
            -abs(args.pendenza_vecchia))
    print(f"\nScritta {args.uscita} a {args.dpi} dpi")


if __name__ == "__main__":
    main()
