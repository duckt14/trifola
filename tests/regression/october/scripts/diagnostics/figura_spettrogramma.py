#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Lo spettrogramma delle dieci ore: l'attivita' arriva a ondate?

  A  lo spettrogramma: tempo in orizzontale, frequenza in verticale,
     potenza a colore
  B  la traccia, allineata sotto, per leggere le due cose insieme
  C  la potenza in tre bande, ora per ora
  D  lo stesso spettrogramma sul controllo a ingresso cortocircuitato

PERCHE' IL PANNELLO D NON E' UN DI PIU'.
Uno spettrogramma e' una mappa a colori, e una mappa a colori mostra
sempre qualcosa: anche su rumore puro si vedono chiazze, e l'occhio le
legge come struttura. Senza il controllo accanto, disegnato con la
STESSA scala di colore, non c'e' modo di dire se le ondate del carpoforo
sono reali. Il controllo e' la prova di potenza di questa figura.

PERCHE' IL COLORE E' NORMALIZZATO PER RIGA.
La potenza cala di cinque ordini di grandezza dalle basse alle alte
frequenze: su una scala comune si vedrebbe solo la riga in basso. Ogni
riga di frequenza viene percio' divisa per la propria mediana nel tempo,
e il colore mostra quanto quella frequenza e' piu' o meno attiva del suo
solito. E' una scala divergente centrata su uno, perche' la domanda e'
"sopra o sotto la norma".

Uso:
    python diagnostics/figura_spettrogramma.py --raw-root raw_data \\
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
from matplotlib.colors import LogNorm
from matplotlib.gridspec import GridSpec
from matplotlib.ticker import FixedLocator, NullFormatter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riepilogo import scrivi as scrivi_riepilogo  # noqa: E402
from figura_rumore import (  # noqa: E402
    BLU, ARANCIO, FONDO, INCHIOSTRO, INCHIOSTRO_2, INCHIOSTRO_3,
    carica, imposta_tipografia, stile_assi, limiti_log,
    titolo_e_nota,
)
from figura_segnale import inviluppo, centra  # noqa: E402

# scala divergente blu-rosso con grigio al centro, come prescritto per
# una quantita' che sta sopra o sotto un riferimento
SCALA = "RdBu_r"
ESTREMO = 8.0          # quante volte sopra o sotto la mediana satura il colore

def bande_da(f):
    """Tre bande ricavate dall'intervallo che la finestra consente.

    Erano fisse a 3 e 30 mHz, e con finestre da 600 s la banda bassa
    conteneva una riga sola e spariva senza dirlo. Tre terzi uguali in
    scala logaritmica esistono sempre.
    """
    lo, hi = float(f[0]), float(f[-1])
    a = lo * (hi / lo) ** (1 / 3)
    b = lo * (hi / lo) ** (2 / 3)
    def eti(x):
        return f"{x*1000:.0f} mHz" if x < 1 else f"{x:.2f} Hz"
    return [(f"slow (below {eti(a)})", lo, a),
            (f"middle ({eti(a)} to {eti(b)})", a, b),
            (f"fast (above {eti(b)})", b, hi * 1.01)]


# ------------------------------------------------------------ CALCOLO ----
def spettrogramma(tempo, segnale, finestra_s=600.0, passo_s=120.0):
    passo = float(np.median(np.diff(tempo)))
    fs = 1.0 / passo
    nperseg = max(64, int(finestra_s / passo))
    noverlap = max(0, nperseg - int(passo_s / passo))
    f, t, S = sig.spectrogram(segnale - np.mean(segnale), fs=fs,
                              nperseg=nperseg, noverlap=noverlap,
                              window="hann", detrend="constant",
                              scaling="density")
    buone = f > 0
    f, S, quante = raggruppa_in_frequenza(f[buone], S[buone])
    return f, t, S, quante


def raggruppa_in_frequenza(f, S, per_decade=12):
    """Media le righe di frequenza in bande logaritmiche.

    SENZA QUESTO PASSAGGIO LA MAPPA NON SIGNIFICA NIENTE.
    Ogni cella di uno spettrogramma a finestra singola e' una stima con
    due gradi di liberta': la sua dispersione e' pari al suo valore, e
    varia di un fattore otto anche su rumore perfettamente uniforme.
    Misurato: il contrasto della mappa del carpoforo e quello del
    controllo a ingresso cortocircuitato venivano 7.17x e 7.16x, cioe'
    identici. La mappa stava disegnando la varianza della stima, non il
    segnale, e l'occhio ci leggeva ondate inesistenti.

    Mediando K righe vicine la dispersione scende come la radice di K.
    Le bande sono logaritmiche perche' alle alte frequenze ci sono molte
    piu' righe da mediare, ed e' giusto approfittarne: la risoluzione
    serve dove lo spettro cambia in fretta, cioe' in basso.
    """
    positive = f > 0
    f, S = f[positive], S[positive]
    if len(f) < 4:
        return f, S, np.ones(len(f))
    n = max(6, int(per_decade * np.log10(f[-1] / f[0])))
    bordi = np.logspace(np.log10(f[0]), np.log10(f[-1]), n + 1)
    centri, righe, quante = [], [], []
    for i in range(n):
        dentro = (f >= bordi[i]) & (f < bordi[i + 1])
        if not dentro.any():
            continue
        centri.append(float(np.exp(np.mean(np.log(f[dentro])))))
        righe.append(S[dentro].mean(axis=0))
        quante.append(int(dentro.sum()))
    return np.array(centri), np.array(righe), np.array(quante)


def liscia_nel_tempo(S, finestre=9):
    """Media ogni riga di frequenza su alcune finestre vicine.

    SENZA QUESTO LA MAPPA MISURA IL RUMORE DELLA STIMA, NON IL SEGNALE.
    Anche dopo aver mediato in frequenza, ogni cella resta una stima
    rumorosa: la sua dispersione da cella a cella e' molto maggiore di una
    modulazione lenta. Misurato sui dati veri: il contrasto della mappa
    del carpoforo veniva 2.48x e quello del cortocircuito 3.44x, cioe' il
    preparato sembrava MENO strutturato del controllo, mentre la potenza
    nelle bande variava di venticinque volte nel corso della notte. Il
    numero che si guardava era la dispersione fra celle vicine, e quella
    e' quasi tutta rumore di stima.

    Mediando nove finestre - un'ora e mezza - il rumore di stima scende di
    tre volte e la modulazione lenta resta. Il controllo riceve lo stesso
    trattamento, quindi il confronto resta corretto.
    """
    if S.shape[1] < 3 * finestre:
        return S
    nucleo = np.ones(finestre) / finestre
    return np.vstack([np.convolve(riga, nucleo, mode="same")
                      for riga in S])


def normalizza_per_riga(S, finestre=9):
    """Ogni frequenza rispetto al proprio solito, ripulita dal rumore."""
    L = liscia_nel_tempo(S, finestre)
    mediane = np.median(L, axis=1, keepdims=True)
    mediane[mediane <= 0] = np.nan
    # i bordi della convoluzione sono mediati su meno finestre: si tolgono
    orlo = finestre // 2
    R = L / mediane
    if R.shape[1] > 2 * orlo + 3 and orlo:
        R[:, :orlo] = np.nan
        R[:, -orlo:] = np.nan
    return R


# NumPy 2 ha rinominato trapz in trapezoid, e trapz emette un avviso di
# deprecazione. Si sceglie una volta sola quella che esiste, invece di
# pretendere una versione di NumPy per far girare un grafico.
_integra = getattr(np, "trapezoid", None) or np.trapz


def potenza_in_bande(f, t, S):
    fuori = {}
    for nome, lo, hi in bande_da(f):
        dentro = (f >= lo) & (f < hi)
        if dentro.sum() < 2:
            continue
        fuori[nome] = np.sqrt(_integra(S[dentro], f[dentro], axis=0))
    return fuori


# ----------------------------------------------------------- PANNELLI ----
def disegna_mappa(ax, f, t, R, titolo, titoli, mostra_x=True):
    ax.set_title(titolo, loc="left", fontsize=11, fontweight="semibold",
                 fontfamily=titoli, color=INCHIOSTRO, pad=10)
    mappa = ax.pcolormesh(t / 3600.0, f, R, cmap=SCALA, shading="auto",
                          norm=LogNorm(vmin=1.0 / ESTREMO, vmax=ESTREMO))
    ax.set_yscale("log")
    ax.set_ylabel("Frequency  (Hz)")
    if mostra_x:
        ax.set_xlabel("Time  (hours)")
    else:
        ax.set_xticklabels([])
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(length=3, width=0.8)
    return mappa


def pannello_traccia(ax, tempo, segnale, titoli):
    titolo_e_nota(ax, "B   The trace, on the same time axis", "", titoli,
                  fontsize=11)
    t, basso, alto = inviluppo(tempo / 3600.0, centra(segnale))
    # come in figura_segnale: senza bordo la traccia sparisce dove il
    # segnale e' quieto, perche' la banda min-max ha altezza zero
    ax.fill_between(t, basso, alto, color=BLU, lw=1.2, edgecolor=BLU,
                    alpha=0.9, zorder=3)
    ax.set_xlabel("Time  (hours)")
    ax.set_ylabel("Potential  (µV)")
    stile_assi(ax)


def pannello_bande(ax, t, bande, titoli):
    """Le tre bande, con una LEGENDA e non etichette a fine linea.

    Le tre curve finiscono quasi allo stesso livello, quindi le etichette
    appoggiate al loro estremo si accavallavano fra loro e sulle linee.
    Scostarle di qualche punto non bastava: quando tre curve convergono
    non esiste una posizione buona, e l'identificazione va spostata fuori
    dal grafico.
    """
    titolo_e_nota(ax, "C   Power in three bands, through the night", "",
                  titoli, fontsize=11, spazio=17)
    colori = (BLU, ARANCIO, INCHIOSTRO_3)
    tutti = []
    for (nome, serie), colore in zip(bande.items(), colori):
        ax.plot(t / 3600.0, serie, color=colore, lw=1.6, zorder=3,
                label=nome)
        tutti += list(serie)
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.005), ncol=3,
              fontsize=8.5, labelcolor=INCHIOSTRO_2, borderaxespad=0.0,
              handlelength=1.5, columnspacing=1.4)
    ax.set_yscale("log")
    ax.set_xlabel("Time  (hours)")
    ax.set_ylabel("Amplitude in band  (µV)")
    stile_assi(ax)
    limiti_log(ax, tutti, margine=1.4)


# ------------------------------------------------------------- FIGURA ----
def disegna(dati, uscita, dpi, nota, finestra_s):
    famiglia, titoli = imposta_tipografia()
    fig = plt.figure(figsize=(16.0, 11.2))
    griglia = GridSpec(4, 2, figure=fig,
                       height_ratios=[0.12, 1.0, 0.62, 1.0],
                       hspace=0.55, wspace=0.24,
                       left=0.055, right=0.95, top=0.955, bottom=0.075)

    carpo = dati["Carpophore"]
    f, t, S, _ = carpo["spettro"]
    R = normalizza_per_riga(S)

    fig.text(0.055, 0.982, "Does the activity come in bouts?",
             fontsize=20, fontweight="semibold", fontfamily=titoli,
             color=INCHIOSTRO, va="top")
    fig.text(0.055, 0.945, sottotitolo(dati, R),
             fontsize=12, color=INCHIOSTRO_2, va="top")

    ax_a = fig.add_subplot(griglia[1, :])
    mappa = disegna_mappa(ax_a, f, t, R,
                          "A   Carpophore: each frequency against its own "
                          "usual level", titoli, mostra_x=False)
    barra = fig.colorbar(mappa, ax=ax_a, pad=0.012, aspect=18,
                         ticks=FixedLocator([1/8, 1/4, 1/2, 1, 2, 4, 8]))
    barra.ax.set_yticklabels(["1/8", "1/4", "1/2", "1", "2", "4", "8"])
    barra.set_label("Power relative to that frequency's median",
                    fontsize=9, color=INCHIOSTRO_2)
    barra.outline.set_visible(False)

    ax_b = fig.add_subplot(griglia[2, :])
    pannello_traccia(ax_b, carpo["tempo"], carpo["segnale"], titoli)
    ax_b.set_xlim(ax_a.get_xlim())

    ax_c = fig.add_subplot(griglia[3, 0])
    pannello_bande(ax_c, t, carpo["bande"], titoli)

    # IL CONTROLLO DA MOSTRARE E' IL PIU' SEVERO DISPONIBILE.
    # Il cortocircuito esclude l'elettronica ma non i cavi; la prova con
    # gli elettrodi esclude anche quelli. Quando c'e', e' lei il termine
    # di paragone che conta.
    controllo = dati.get("Electrodes") or dati.get("Shorted input")
    nome_controllo = ("Electrodes in a dead substrate"
                      if "Electrodes" in dati else "Shorted input")
    if controllo is not None:
        fc, tc, Sc, _ = controllo["spettro"]
        ax_d = fig.add_subplot(griglia[3, 1])
        disegna_mappa(ax_d, fc, tc, normalizza_per_riga(Sc),
                      f"D   {nome_controllo}, same colour scale: what no "
                      f"structure looks like", titoli)

    fig.text(0.055, 0.022, nota, fontsize=8.5, color=INCHIOSTRO_3)
    fig.text(0.95, 0.022,
             "Schizophyllum commune · single electrode pair · "
             "Rivalta di Torino",
             fontsize=8.5, color=INCHIOSTRO_3, ha="right")

    fig.savefig(uscita, dpi=dpi, bbox_inches="tight", pad_inches=0.35)
    plt.close(fig)


def contrasto_per_riga(R):
    """Quanto ogni riga di frequenza si discosta dal proprio solito.

    Sul logaritmo, perche' il rapporto 1/4 e il rapporto 4 sono la stessa
    distanza dal normale.
    """
    fuori = []
    for riga in R:
        v = np.log2(riga[np.isfinite(riga) & (riga > 0)])
        fuori.append(float(np.percentile(np.abs(v), 90)) if len(v)
                     else np.nan)
    return np.array(fuori)


def contrasto(R):
    v = contrasto_per_riga(R)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def confronto_riga_per_riga(f_a, R_a, f_b, R_b):
    """Di quante volte la mappa A oscilla piu' di B, alle stesse frequenze.

    IL CONFRONTO VA FATTO RIGA CONTRO RIGA.
    Il contrasto di una riga dipende da quante righe grezze sono state
    mediate per ottenerla, e quel numero cambia di cento volte fra la
    banda piu' bassa e la piu' alta. Confrontando i due numeri complessivi
    si confrontano in realta' due miscele diverse di righe rumorose e
    righe pulite. Appaiando le frequenze, invece, la varianza della stima
    e' la stessa nei due termini e si semplifica.

    LA MEDIANA SU TUTTE LE RIGHE E' LA STATISTICA SBAGLIATA.
    L'attivita' di un organismo non e' distribuita su tutte le frequenze:
    sta in poche bande. Su un sintetico con venticinque eventi noti la
    mediana fra le righe dava 1.00, cioe' "nessuna struttura", perche' le
    molte righe senza segnale annegavano le poche con. Conta il MASSIMO,
    e conta sapere a quale frequenza cade.
    """
    ca = contrasto_per_riga(R_a)
    cb = contrasto_per_riga(R_b)
    frequenze, rapporti = [], []
    for fi, va in zip(f_a, ca):
        if not np.isfinite(va):
            continue
        j = int(np.argmin(np.abs(np.log(f_b) - np.log(fi))))
        if np.isfinite(cb[j]) and cb[j] > 0:
            frequenze.append(fi)
            rapporti.append(2 ** va / 2 ** cb[j])
    if not rapporti:
        return {"massimo": float("nan"), "frequenza": float("nan"),
                "mediana": float("nan"), "frequenze": [], "rapporti": []}
    rapporti = np.array(rapporti)
    frequenze = np.array(frequenze)
    k = int(np.argmax(rapporti))
    return {"massimo": float(rapporti[k]),
            "frequenza": float(frequenze[k]),
            "mediana": float(np.median(rapporti)),
            "frequenze": frequenze, "rapporti": rapporti}


def leggi_confronto(conf):
    """Dai due numeri al tipo di struttura.

    La prova su sintetici di natura nota ha mostrato che mediana e
    massimo non dicono la stessa cosa, e che la differenza e' proprio il
    TIPO di struttura:

      stazionario          mediana 0.99, massimo 1.35  -> niente
      ampiezza che cresce  mediana 1.51, massimo 1.76  -> tutto lo spettro
      raffiche di 5 min    mediana 1.01, massimo 8.35  -> una scala sola

    Una modulazione generale dell'ampiezza alza TUTTE le righe, quindi la
    mediana; delle raffiche a una scala precisa alzano UNA riga, quindi
    solo il massimo. Guardare un numero solo avrebbe confuso i due casi.
    """
    m, mx, fr = conf["mediana"], conf["massimo"], conf["frequenza"]
    if not np.isfinite(mx):
        return "nulla", ""
    if m > 1.3:
        return "generale", (f"the whole spectrum rises and falls together "
                            f"(median {m:.2f}×): what changes through the "
                            f"night is the overall level of activity, not "
                            f"one rhythm")
    if mx > 1.5:
        return "scala", (f"around {fr*1000:.1f} mHz — about "
                         f"{1/(fr*60):.0f} minutes — the carpophore swings "
                         f"{mx:.1f} times more than the shorted control: "
                         f"the bouts are real and they have a timescale")
    return "nulla", (f"at every frequency the carpophore map swings about "
                     f"as much as the shorted control (at most {mx:.1f}×): "
                     f"on this evidence the patches are what noise looks "
                     f"like, not bouts of activity")


def sottotitolo(dati, R):
    c = contrasto(R)
    corto = dati.get("Electrodes") or dati.get("Shorted input")
    if corto is None:
        return (f"Ten hours on the carpophore; nine tenths of the map sits "
                f"within a factor {2**c:.1f} of each frequency's usual "
                f"level.")
    fa = dati["Carpophore"]["spettro"][0]
    fb, _, Sb, _ = corto["spettro"]
    conf = confronto_riga_per_riga(fa, R, fb, normalizza_per_riga(Sb))
    tipo, frase = leggi_confronto(conf)
    if not frase:
        return "Ten hours on the carpophore, with the shorted control."
    return frase[0].upper() + frase[1:] + "."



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
        description="Spettrogramma delle dieci ore")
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
    parser.add_argument("--finestra-s", type=float, default=600.0,
                        help="durata della finestra dello spettrogramma: "
                             "decide il compromesso fra risoluzione in "
                             "tempo e in frequenza")
    parser.add_argument("--uscita", default="spettrogramma.png")
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--json", default=None,
                        help="dove scrivere i numeri chiave in formato "
                             "JSON, per chi concatena gli script")
    args = parser.parse_args()

    print("Figura: spettrogramma")
    dati = {}

    def prendi(radice, nome, salta):
        tempo, segnale = carica(radice)
        if tempo is None:
            motivo = (f"contatore non sano ({segnale['giri']} giri)"
                      if isinstance(segnale, dict) else "nessun dato")
            print(f"  {nome}: {motivo}")
            return
        if salta > 0:
            dentro = tempo >= salta * 3600
            if int(dentro.sum()) > 1000:
                tempo = tempo[dentro] - tempo[dentro][0]
                segnale = segnale[dentro]
        f, t, S, quante = spettrogramma(tempo, segnale,
                                        args.finestra_s)
        dati[nome] = {"tempo": tempo, "segnale": segnale,
                      "spettro": (f, t, S, quante),
                      "bande": potenza_in_bande(f, t, S)}
        print(f"  {nome}: {len(segnale)} campioni, {tempo[-1]/3600:.2f} h, "
              f"{len(t)} finestre da {args.finestra_s:.0f} s, "
              f"{len(f)} bande di frequenza "
              f"(da {quante.min()} a {quante.max()} righe mediate ciascuna)")
        print(f"           contrasto della mappa (90mo percentile): "
              f"{2**contrasto(normalizza_per_riga(S)):.2f}x")

    prendi(args.raw_root, "Carpophore", args.salta_ore)
    if "Carpophore" not in dati:
        sys.exit(1)
    if args.corto_root:
        prendi(args.corto_root, "Shorted input", 0.0)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Electrodes",
               salta_elettrodi(args))

    # con tre registrazioni il confronto si fa contro ciascun controllo,
    # perche' dicono cose diverse: il corto esclude l'elettronica, gli
    # elettrodi escludono anche il cavo
    confronti = {}
    for nome_c in ("Shorted input", "Electrodes"):
        corto = dati.get(nome_c)
        if corto is None:
            continue
        fa, _, Sa, _ = dati["Carpophore"]["spettro"]
        fb, _, Sb, _ = corto["spettro"]
        conf = confronto_riga_per_riga(fa, normalizza_per_riga(Sa),
                                       fb, normalizza_per_riga(Sb))
        tipo, _ = leggi_confronto(conf)
        print(f"\n  Confronto riga per riga con «{nome_c}»:")
        print(f"    mediana fra le bande : {conf['mediana']:.2f}x"
              f"   (sopra 1.3 = tutto lo spettro si muove insieme)")
        print(f"    massimo              : {conf['massimo']:.2f}x a "
              f"{conf['frequenza']*1000:.2f} mHz "
              f"({1/(conf['frequenza']*60):.0f} min)"
              f"   (sopra 1.5 = una scala temporale precisa)")
        verdetti = {
            "generale": "MODULAZIONE GENERALE DELL'ATTIVITA'",
            "scala": "RAFFICHE A UNA SCALA PRECISA",
            "nulla": "NIENTE CHE IL RUMORE NON SPIEGHI"}
        print(f"  -> {verdetti[tipo]}")
        confronti[nome_c] = {
            "mediana": round(float(conf["mediana"]), 2),
            "massimo": round(float(conf["massimo"]), 2),
            "frequenza_Hz": round(float(conf["frequenza"]), 5),
            "lettura": verdetti[tipo]}
        print(f"\n    {'banda (mHz)':>12} {'rapporto':>10}")
        for fi, ri in zip(conf["frequenze"], conf["rapporti"]):
            if ri > 1.2:
                print(f"    {fi*1000:>12.2f} {ri:>9.2f}x")

    for nome, serie in dati["Carpophore"]["bande"].items():
        print(f"  banda {nome:>22}: da {serie.min():.3f} a "
              f"{serie.max():.3f} uV, rapporto {serie.max()/serie.min():.1f}x")

    scrivi_riepilogo(args.json, {
        "script": "figura_spettrogramma",
        "finestra_s": args.finestra_s,
        "confronti": confronti,
        "bande": {nome: {"minimo_uV": round(float(s.min()), 3),
                         "massimo_uV": round(float(s.max()), 3),
                         "rapporto": round(float(s.max() / s.min()), 1)}
                  for nome, s in dati["Carpophore"]["bande"].items()},
    })

    nota = (f"Spectrogram, {args.finestra_s:.0f} s windows. Each frequency "
            f"row is divided by its own median over time, so colour shows "
            f"departure from that frequency's usual level, not absolute "
            f"power.")
    disegna(dati, args.uscita, args.dpi, nota, args.finestra_s)
    print(f"\nScritta {args.uscita} a {args.dpi} dpi")


if __name__ == "__main__":
    main()
