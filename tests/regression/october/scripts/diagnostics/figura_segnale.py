#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Che aspetto ha il segnale. La figura che mancava.

Finora abbiamo misurato il segnale senza mai guardarlo. Questa figura lo
mostra, accanto al controllo a ingresso cortocircuitato e sulla stessa
scala verticale, a tre ingrandimenti: dieci ore, un'ora, un minuto.

  A  le dieci ore intere, le due registrazioni sovrapposte
  B  un'ora
  C  un minuto
  D  la distribuzione dei salti fra campioni consecutivi

PERCHE' LA SCALA VERTICALE E' LA STESSA NEI TRE PANNELLI DI SINISTRA.
Due tracce disegnate ognuna sulla propria scala sembrano sempre uguali:
e' il modo piu' facile di mentire con un grafico. Qui il confronto e'
proprio sull'ampiezza, quindi gli assi sono condivisi e il corto appare
per quello che e', cioe' una riga piatta.

PERCHE' L'ORA E IL MINUTO NON SONO SCELTI A MANO.
Si prende l'ora la cui dispersione e' piu' vicina alla MEDIANA di tutte
le ore, non la piu' movimentata: scegliere il tratto piu' bello e'
l'errore che rende una figura inutilizzabile come prova. La regola e'
dichiarata nel piede della figura.

PERCHE' IL DISEGNO NON SOTTOCAMPIONA.
183.000 punti non entrano in 1500 pixel. Prendere un punto ogni 120
cancellerebbe proprio gli eventi brevi che stiamo cercando. Si disegna
invece, per ogni colonna di pixel, il minimo e il massimo dei campioni
che vi cadono: la forma e' identica a quella del grafico completo e
nessun estremo va perduto.

Uso:
    python diagnostics/figura_segnale.py --raw-root raw_data \\
        --corto-root raw_data_corto
"""

import argparse
import sys
from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec
from matplotlib.ticker import FixedLocator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from figura_rumore import (  # noqa: E402
    BLU, ARANCIO, ACQUA, FONDO, INCHIOSTRO, INCHIOSTRO_2, INCHIOSTRO_3, GRIGLIA,
    carica, imposta_tipografia, stile_assi, titolo_e_nota,
)

ORE_ZOOM = 1.0
MINUTI_ZOOM = 1.0


# ------------------------------------------------------------ DISEGNO ----
def inviluppo(tempo, segnale, colonne=1600):
    """Minimo e massimo per colonna di pixel: niente estremi perduti."""
    n = len(segnale)
    if n <= colonne * 2:
        return tempo, segnale, segnale
    bordi = np.linspace(0, n, colonne + 1).astype(int)
    t, basso, alto = [], [], []
    for i in range(colonne):
        a, b = bordi[i], bordi[i + 1]
        if b <= a:
            continue
        pezzo = segnale[a:b]
        t.append(tempo[a])
        basso.append(pezzo.min())
        alto.append(pezzo.max())
    return np.array(t), np.array(basso), np.array(alto)


def traccia(ax, tempo, segnale, colore, etichetta, scala=1.0):
    """Una traccia, come banda min-max se e' lunga, come linea se e' corta."""
    t, basso, alto = inviluppo(tempo * scala, segnale)
    # LO SPESSORE DEL BORDO NON E' UN DETTAGLIO ESTETICO.
    # Una banda min-max ha altezza zero dove il segnale e' quieto, e con
    # lw=0 li' non si disegna NIENTE: la traccia spariva proprio nei
    # tratti tranquilli. Il bordo le da' uno spessore minimo ovunque.
    if basso is alto:
        ax.plot(t, basso, color=colore, lw=1.4, zorder=3)
    else:
        ax.fill_between(t, basso, alto, color=colore, lw=1.2,
                        edgecolor=colore, alpha=0.9, zorder=3)
    return etichetta


def centra(segnale):
    """Si toglie il livello continuo: qui interessa la variazione."""
    return segnale - np.median(segnale)


def ora_tipica(tempo, segnale, durata_s):
    """L'inizio del tratto la cui dispersione e' piu' vicina alla mediana.

    Non il piu' movimentato: quello sarebbe scegliere il risultato.
    """
    passo = float(np.median(np.diff(tempo)))
    larghezza = int(durata_s / passo)
    if larghezza < 10 or len(segnale) < 2 * larghezza:
        return 0
    inizi = np.arange(0, len(segnale) - larghezza, larghezza)
    disp = np.array([np.std(segnale[i:i + larghezza]) for i in inizi])
    if not len(disp):
        return 0
    return int(inizi[int(np.argmin(np.abs(disp - np.median(disp))))])


def pannello_traccia(ax, dati, titolo, titoli, durata_s=None, inizio=None,
                     unita="h", limiti=None, nota="", spazio=0):
    titolo_e_nota(ax, titolo, nota, titoli, fontsize=11, spazio=spazio)
    divisore = 3600.0 if unita == "h" else (60.0 if unita == "min" else 1.0)

    for nome, (tempo, segnale, colore) in dati.items():
        t, s = tempo, segnale
        if durata_s is not None:
            i0 = inizio if inizio is not None else 0
            passo = float(np.median(np.diff(t)))
            i1 = min(len(s), i0 + int(durata_s / passo))
            t, s = t[i0:i1] - t[i0], s[i0:i1]
        traccia(ax, t, centra(s), colore, nome, scala=1.0 / divisore)

    ax.set_xlabel({"h": "Time (hours)", "min": "Time (minutes)",
                   "s": "Time (seconds)"}[unita])
    ax.set_ylabel("Potential  (µV, centred)")
    stile_assi(ax)
    if limiti:
        ax.set_ylim(*limiti)


def cifra_tonda(v):
    """Il numero tondo piu' grande che non superi v: 1, 2, 5, 10, 20..."""
    if not np.isfinite(v) or v <= 0:
        return 1.0
    potenza = 10.0 ** np.floor(np.log10(v))
    for passo in (5.0, 2.0, 1.0):
        if passo * potenza <= v:
            return passo * potenza
    return potenza


def pannello_strisce(fig, posizione, dati, titolo, titoli, nota=""):
    """Pannello A: una striscia per registrazione, ognuna con la sua scala.

    UNA SOLA SCALA NON PUO' MOSTRARE TRE AMPIEZZE COSI' DIVERSE.
    Cortocircuito, carpoforo ed elettrodi stanno su tre ordini di
    grandezza: ~0.04, ~2 e ~490 uV di deviazione. Su un asse solo, scelto
    per non tagliare la traccia piu' ampia, le altre due diventano due
    righe piatte sovrapposte sullo zero e non si distinguono nemmeno fra
    loro. Qui ogni registrazione ha la propria striscia e la propria
    scala, e l'asse verticale di ciascuna porta i numeri veri: il
    confronto di ampiezza si legge sulle cifre, che e' esatto, invece che
    sull'altezza apparente, che qui sarebbe falsa. L'altezza apparente
    resta il metro del confronto nel pannello B, dove la scala e' una
    sola e il paragone e' fra grandezze confrontabili.
    """
    nomi = list(dati)
    sotto = GridSpecFromSubplotSpec(len(nomi), 1, subplot_spec=posizione,
                                    hspace=0.22)
    assi = []
    for i, nome in enumerate(nomi):
        tempo, segnale, colore = dati[nome]
        ax = fig.add_subplot(sotto[i], sharex=assi[0] if assi else None)
        assi.append(ax)

        s = centra(segnale)
        traccia(ax, tempo, s, colore, nome, scala=1.0 / 3600.0)

        picco = float(np.percentile(np.abs(s), 99.9))
        ax.set_ylim(-1.35 * picco, 1.35 * picco)
        stile_assi(ax)

        # Tre tacche e basta: la striscia e' bassa, e un numero tondo si
        # legge al volo meglio di un -487.3 preciso e inutile.
        tacca = cifra_tonda(picco)
        ax.yaxis.set_major_locator(FixedLocator([-tacca, 0.0, tacca]))
        ax.set_yticklabels([f"{-tacca:g}", "0", f"{tacca:g}"])
        ax.set_ylabel(f"{nome}\n(µV)", fontsize=9, color=colore,
                      linespacing=1.4)

        if i < len(nomi) - 1:
            ax.tick_params(labelbottom=False)
        else:
            ax.set_xlabel("Time (hours)")

    if assi:
        titolo_e_nota(assi[0], titolo, nota, titoli, fontsize=11)
    return assi


def pannello_salti(ax, dati, titoli, ritardo_s=30.0):
    """Distribuzione delle variazioni su una scala temporale scelta.

    NON le differenze fra campioni consecutivi. Quelle vedono solo cio'
    che cambia in due decimi di secondo, e su uno spike biologico che sale
    in un minuto non mostrano nulla: e' lo stesso difetto che rendeva
    cieco il rilevatore del raccolto. Qui si guarda la variazione su
    trenta secondi, che e' la scala degli eventi cercati.

    Come si legge: se le variazioni fossero solo rumore, anche colorato,
    la distribuzione sarebbe gaussiana. Code piu' pesanti della gaussiana
    vogliono dire che qualcosa produce variazioni grandi piu' spesso di
    quanto il caso consenta, cioe' eventi discreti.
    """
    titolo_e_nota(ax, f"C   Change over {ritardo_s:.0f} s: are there "
                      f"discrete events?",
                  "Tails above the dashed line mean events; sitting on it "
                  "means noise only.", titoli, fontsize=11)

    for nome, (tempo, segnale, colore) in dati.items():
        passo = float(np.median(np.diff(tempo)))
        salto = max(1, int(ritardo_s / passo))
        if len(segnale) <= salto + 10:
            continue
        d = segnale[salto:] - segnale[:-salto]
        d = d[np.isfinite(d)]
        if not len(d):
            continue
        sigma = 1.4826 * np.median(np.abs(d - np.median(d)))
        if sigma <= 0:
            continue
        # in unita' di sigma, cosi' le due distribuzioni si sovrappongono
        # e la domanda diventa la forma, non l'ampiezza
        z = (d - np.median(d)) / sigma
        bordi = np.linspace(-8, 8, 161)
        conta, _ = np.histogram(z, bins=bordi, density=True)
        centri = 0.5 * (bordi[1:] + bordi[:-1])
        unita = (f"{sigma*1000:.0f} nV" if sigma < 1
                 else f"{sigma:.2f} \u00b5V")
        ax.plot(centri, conta, color=colore, lw=1.8, zorder=3,
                label=f"{nome}  ($\\sigma$ = {unita})")

    x = np.linspace(-8, 8, 400)
    ax.plot(x, np.exp(-x**2 / 2) / np.sqrt(2 * np.pi), color=INCHIOSTRO_3,
            lw=1.0, ls=(0, (4, 3)), zorder=2, label="Gaussian")

    ax.set_yscale("log")
    ax.set_ylim(1e-5, 1.0)
    ax.set_xlim(-8, 8)
    ax.set_xlabel("Change over the window  (in units of $\\sigma$)")
    ax.set_ylabel("Density")
    stile_assi(ax)
    # in alto a sinistra: sotto la campana le code dei tre istogrammi
    # arrivano fino ai bordi, e la legenda ci finiva sopra
    ax.legend(fontsize=8.5, labelcolor=INCHIOSTRO_2, loc="upper left",
              borderpad=0.7)


# ------------------------------------------------------------- FIGURA ----
def disegna(dati, uscita, dpi, nota, ritardo_s=30.0):
    famiglia, titoli = imposta_tipografia()
    fig = plt.figure(figsize=(16.0, 11.4))
    griglia = GridSpec(3, 2, figure=fig, height_ratios=[0.13, 1.35, 1.0],
                       hspace=0.52, wspace=0.24,
                       left=0.055, right=0.965, top=0.95, bottom=0.095)

    # IL PANNELLO B PRENDE LA SCALA DAL SOLO CARPOFORO.
    # E' il pannello in cui la scala e' una sola e le altezze disegnate
    # vanno quindi confrontate fra loro. La scala la detta il carpoforo,
    # che e' il soggetto della misura; il pannello A, a strisce, mostra
    # invece ogni registrazione sulla propria.
    def estensione(tracce, quantile=99.9, margine=1.15):
        picchi = [float(np.percentile(np.abs(centra(t[1])), quantile))
                  for t in tracce]
        if not picchi:
            return None
        m = margine * max(picchi)
        return (-m, m)

    carpo = dati.get("Carpophore")
    altezza_carpo = estensione([carpo]) if carpo is not None else None

    fig.text(0.055, 0.975, "What the instrument records",
             fontsize=20, fontweight="semibold", fontfamily=titoli,
             color=INCHIOSTRO, va="top")
    fig.text(0.055, 0.933, sottotitolo(dati),
             fontsize=12, color=INCHIOSTRO_2, va="top")

    pannello_strisce(fig, griglia[1, :], dati,
                     "A   The whole recording, one strip per channel",
                     titoli, nota=confronto_scale(dati))

    inizio = (ora_tipica(carpo[0], carpo[1], ORE_ZOOM * 3600)
              if carpo is not None else 0)

    # NEL PANNELLO B LA SCALA E' UNA SOLA, QUINDI CI STA CHI CI STA.
    # La scala la detta il carpoforo. Una traccia molto piu' ampia non
    # verrebbe mostrata ma solo tagliata: una banda piena da bordo a
    # bordo che copre le altre due senza dire niente. Chi non ci sta
    # viene lasciato fuori e il pannello lo dichiara.
    dati_b, esclusi = {}, []
    for nome, voce in dati.items():
        largo = float(np.percentile(np.abs(centra(voce[1])), 99.9))
        if (carpo is None or nome == "Carpophore"
                or largo <= 3.0 * float(np.percentile(np.abs(centra(carpo[1])),
                                                      99.9))):
            dati_b[nome] = voce
        else:
            esclusi.append(nome)

    nota_b = "Vertical scale set by the carpophore alone, to show its detail."
    if esclusi:
        nota_b += ("\n" + " and ".join(esclusi)
                   + ": not shown here, too wide for this scale; "
                     "see panel A.")

    ax_b = fig.add_subplot(griglia[2, 0])
    pannello_traccia(ax_b, dati_b, "B   One hour", titoli,
                     durata_s=ORE_ZOOM * 3600, inizio=inizio, unita="min",
                     limiti=altezza_carpo, nota=nota_b, spazio=22)
    legenda(ax_b, dati_b, righe_nota=nota_b.count("\n") + 1)

    ax_c = fig.add_subplot(griglia[2, 1])
    pannello_salti(ax_c, dati, titoli, ritardo_s=ritardo_s)

    fig.text(0.055, 0.042, nota, fontsize=8.5, color=INCHIOSTRO_3,
             va="top", linespacing=1.5)
    fig.text(0.965, 0.042,
             "Schizophyllum commune · single electrode pair · "
             "Rivalta di Torino",
             fontsize=8.5, color=INCHIOSTRO_3, ha="right")

    fig.savefig(uscita, dpi=dpi, bbox_inches="tight", pad_inches=0.35)
    plt.close(fig)


def legenda(ax, dati, righe_nota=1):
    """La legenda sopra il riquadro, su una riga tutta sua.

    Dentro finiva sulle tracce: queste riempiono tutta la larghezza e
    tutta l'altezza, quindi non esiste un angolo libero. Sopra il
    riquadro c'e' pero' anche la didascalia, che e' lunga: la legenda
    sale percio' di tante righe quante ne occupa la didascalia, e
    l'altezza di una riga si ricava dall'altezza vera del pannello.
    """
    from matplotlib.patches import Patch
    altezza_pt = ax.get_position().height * ax.figure.get_figheight() * 72.0
    y = 1.012 + (13.0 * max(righe_nota, 0) + 5.0) / max(altezza_pt, 1.0)
    ax.legend(handles=[Patch(facecolor=c, label=n)
                       for n, (_, _, c) in dati.items()],
              loc="lower left", bbox_to_anchor=(0.0, y),
              fontsize=9.5, labelcolor=INCHIOSTRO_2, ncol=len(dati),
              frameon=False, borderaxespad=0.0, handlelength=1.4,
              columnspacing=1.6)


def confronto_scale(dati):
    """La frase che rende leggibile il pannello A a strisce.

    Senza questa riga il lettore confronta le altezze disegnate, che
    nelle strisce non sono confrontabili. Il rapporto va detto a parole.
    """
    carpo = dati.get("Carpophore")
    if carpo is None or len(dati) < 2:
        return "Each strip has its own vertical scale."
    base = float(np.std(centra(carpo[1])))
    if base <= 0:
        return "Each strip has its own vertical scale."
    pezzi = []
    for nome, (_, s, _) in dati.items():
        if nome == "Carpophore":
            continue
        r = float(np.std(centra(s))) / base
        pezzi.append(f"{nome.lower()} {r:.0f}× wider" if r >= 1
                     else f"{nome.lower()} {1.0 / r:.0f}× narrower")
    return ("Each strip has its own vertical scale: against the carpophore, "
            + " and ".join(pezzi) + ". Read the figures, not the height.")


def sottotitolo(dati):
    carpo = dati.get("Carpophore")
    corto = dati.get("Shorted input")
    if carpo is None:
        return "Recording of the shorted input."
    pc = float(np.std(centra(carpo[1])))
    if corto is None:
        return (f"Ten hours on the carpophore: the potential wanders over "
                f"about {6*pc:.1f} µV.")
    ps = float(np.std(centra(corto[1])))
    return (f"The carpophore wanders over roughly {6*pc:.1f} µV; on that "
            f"same scale the shorted instrument is a flat line "
            f"({6*ps*1000:.0f} nV): the excursions are the preparation, "
            f"not the electronics.")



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
        description="Che aspetto ha il segnale registrato")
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
    parser.add_argument("--ritardo-s", type=float, default=30.0,
                        help="scala temporale su cui si misurano le "
                             "variazioni nel pannello C")
    parser.add_argument("--uscita", default="segnale_registrato.png")
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()

    print("Figura: che aspetto ha il segnale")
    dati = {}

    def prendi(radice, nome, colore, salta):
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
            else:
                print(f"  {nome}: --salta-ore {salta:g} lascerebbe troppo "
                      f"poco, si tiene tutto")
        s = centra(segnale)
        print(f"  {nome}: {len(segnale)} campioni, {tempo[-1]/3600:.2f} h, "
              f"escursione {s.max()-s.min():.2f} uV, "
              f"deviazione {np.std(s):.3f} uV")
        dati[nome] = (tempo, segnale, colore)

    prendi(args.raw_root, "Carpophore", BLU, args.salta_ore)
    if args.corto_root:
        prendi(args.corto_root, "Shorted input", ARANCIO, 0.0)
    if args.elettrodi_root:
        prendi(args.elettrodi_root, "Electrodes", ACQUA,
               salta_elettrodi(args))
    if not dati:
        print("Niente da disegnare.")
        sys.exit(1)

    nota = ("Panel B: the hour whose standard deviation is closest to the "
            "median of all hours, not the most active one.\n"
            "Panel A gives each recording its own strip and its own scale, "
            "so read the axis figures, not the apparent height; panel B "
            "puts them on one scale. Traces are drawn as min-max envelopes, "
            "so no extreme is lost to decimation.")
    disegna(dati, args.uscita, args.dpi, nota, args.ritardo_s)
    print(f"\nScritta {args.uscita} a {args.dpi} dpi")


if __name__ == "__main__":
    main()
