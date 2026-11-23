# Rapporto della sessione sessione_2026-11-23_11-45-56

- **Inizio:** 2026-11-23 11:45:56  
- **Fine:** 2026-11-23 11:56:42 (durata 10 min 45 s)  
- **Sorgente:** simulazione  
- **Programma:** USNEA 1.5

## In sintesi

| Nodo | Organismo | Campioni dal vivo | Ridondanza | Recuperati su richiesta | Persi | Fuori portata | RSSI medio (min) | Salti | Riavvii | Peggior stato |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | Monstera | 12912 | 0.50 % | 0.00 % | 0.00 % | 0.00 % | -52 (-52) dBm | 0 | 0 | bene |

*Ridondanza*: campioni arrivati dal vivo con la copia del blocco precedente, perché il loro pacchetto si era perso: ci sono, ma dicono che il collegamento era al limite. *Recuperati su richiesta*: mancavano dal vivo e il nodo li ha rimandati dopo (firmware 1.2): sono nella registrazione, non nell'analisi dal vivo. *Persi*: campioni che mancano davvero, escluse le pause volute che il nodo ha dichiarato (autotest, cambi di configurazione, controlli di sistema), elencate a parte.

## Nodo 1: Monstera

- tipo: pianta  
- indirizzo 5A:11:A7:00:00:01, firmware nodo simulato  
- configurazione finale: 20 SPS, guadagno 16, SINC4, chopper spento  
- campioni ricevuti dal vivo 12912 (con la ridondanza 64), mancanti dal vivo 0, recuperati su richiesta 0, persi 0, corrotti 0, fuori portata 0  
- pacchetti 868, persi 4 (0.46 %)  
- eventi: 0 impulsi, 0 lenti; 0 comuni ad altri organismi, 0 durante una saturazione
- tempo per stato: bene 10.8 min, attenzione 0.0 min, problema 0.0 min
- scheda: avvio numero 6; pacchetti non confermati dalla ricevente 4 su 878 (0.46 %); la ricevente si sente a -54 dBm  

## Nodi ambientali

- nodo 100: sensori BME280, BH1750, errori di lettura 0, pacchetti persi 1.55 %, righe registrate 127, firmware simulato

## Ricevente e programma

- righe ricevute 1060, illeggibili 0, pacchetti 995
- ricevente ricevente sim, canale 1, avvio numero 12
- pacchetti persi nella coda della ricevente 0 (coda al massimo 3 su 32), scartati 0; comandi 0, non confermati dai nodi 0

## Prima della registrazione

USNEA ha monitorato i nodi dalle 11:45:48 alle 11:45:56 (0.1 min) senza registrare. Quei dati non sono nei file della sessione, e nessun numero delle voci precedenti li comprende; li si riporta solo per sapere come si presentava il sistema prima dell'inizio.

- nodo 1 (Monstera): 0.1 min; pacchetti 12, persi 0; campioni ricevuti 176, persi 0; peggior stato bene
  - controllo di sistema delle 11:45:49: autotest riuscito
- nodo 100, ambiente: 0.1 min; pacchetti 2, persi 0; peggior stato bene

