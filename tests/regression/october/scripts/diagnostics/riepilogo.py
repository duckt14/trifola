#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""I numeri chiave di uno script, in un file JSON.

PERCHE' UN FILE E NON IL TESTO A TERMINALE.
Chi concatena gli script ha bisogno di due o tre numeri calcolati dal
passo precedente: la scala temporale scelta dalla scansione, la soglia in
microvolt da imporre uguale a tutte le registrazioni. Rileggerli dal
testo stampato con delle espressioni regolari funziona finche' nessuno
cambia una frase; il giorno che la cambia, l'estrazione fallisce in
silenzio e la catena prosegue con un valore sbagliato o mancante. Un file
a parte invece si rompe rumorosamente, che e' il modo giusto di
rompersi.

Il testo a terminale resta quello di prima: questo file si aggiunge, non
sostituisce niente.
"""

import json
from datetime import datetime
from pathlib import Path


def scrivi(percorso, dati):
    """Scrive `dati` in JSON, se un percorso e' stato chiesto."""
    if not percorso:
        return None
    percorso = Path(percorso)
    percorso.parent.mkdir(parents=True, exist_ok=True)
    dati = dict(dati)
    dati["generato"] = datetime.now().isoformat()
    percorso.write_text(json.dumps(dati, indent=2))
    print(f"      riepilogo in {percorso}")
    return percorso


def leggi(percorso):
    """Rilegge un riepilogo. Restituisce {} se non c'e' o e' illeggibile.

    Chi chiama deve poter distinguere «non c'e'» da «c'e' e dice zero»:
    per questo torna un dizionario vuoto e non solleva.
    """
    try:
        return json.loads(Path(percorso).read_text())
    except Exception:
        return {}
