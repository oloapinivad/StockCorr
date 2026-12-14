# Revisione del codice – StockCorr (14/12/2026)

Cosa è stato controllato: logica di valutazione (`stats`, `quickview`, `evaluate`, `redundancy`), app e interfaccia
(`app.py`, `ui/`), dati e configurazione, portabilità. Verifica: 47 test (16 nuovi), avvio dell'app sui dati reali,
avvio «da zero» da un pacchetto estratto in una cartella vuota con il portafoglio di esempio.

## A. Inconsistenze di valutazione

| # | Gravità | Problema | Stato |
|---|---|---|---|
| V1 | alta | Il numero «Effetto sul rischio» era sempre a 2 anni, mentre il verdetto usava il periodo scelto. Con «Massimo» il verdetto usava ancora l'effetto a 2 anni. Stessa pagina, due numeri diversi. | corretto |
| V2 | alta | Il riferimento di classe (ACWI / Euro Aggregate) per il verdetto di rischio usava sempre 2 anni, anche con «Massimo»: confronto tra periodi diversi. | corretto |
| V3 | alta | I colori delle posizioni in «Portafoglio» restavano in cache cambiando la soglia di ridondanza (o il portafoglio): colore ≠ giudizio nella pagina della posizione. | corretto (chiave di cache completa + impronta dei file) |
| V4 | alta | Un titolo già in portafoglio, inserito in «Valuta un titolo», veniva confrontato con un portafoglio che lo contiene: sovrapposizione 1,00 con se stesso, correlazioni gonfiate, giudizio falso. | corretto: l'app lo riconosce e rimanda a «Valuta a ritroso» |
| V5 | media | La settimana in corso (1-4 sedute) entrava tra i rendimenti settimanali: confronta una settimana parziale con settimane intere. | corretto |
| V6 | media | Sovrapposizione: con r = soglia il verdetto diceva «Alta», mentre l'avviso e l'analisi di ridondanza dicevano «duplica». Con soglia bassa (0,3–0,5) le fasce erano disordinate. | corretto: r ≥ soglia = duplica; fasce proporzionali alla soglia |
| V7 | media | La liquidità per l'indice di Sharpe era «la posizione che si chiama XEON». Per chi non la ha, due verdetti sparivano senza spiegazione. | corretto: `cash:` in config, indipendente dal portafoglio |
| V8 | media | Il giudizio cambia molto col periodo (es. Oro: «Poco sensato» a 1 anno, «Ha molto senso» a 5) e nulla lo diceva. | aggiunta la riga «Lo stesso giudizio su altri periodi» con avviso se instabile |
| V9 | bassa | Le frasi di «Lettura» non dichiaravano il periodo. | corretto |
| V10 | bassa | La stessa logica di giudizio era scritta in tre punti dell'app (scheda, posizioni, colori). | unificata in `judge()` |

### Aperti: decisioni tue (non cambiate perché toccano il metodo)
1. ~~Rendimento per rischio e calo massimo pesavano 2/6 della sintesi su un periodo di 1 anno~~ → **risolto**: default 3 anni;
   la sintesi usa i 4 verdetti strutturali, i due verdetti sul passato restano come contesto (`CONTEXT_LABELS`).
2. **Titoli non in euro**: ora l'avviso è esplicito ma non c'è conversione del cambio: serve una quotazione in EUR.
3. **BTP da Portfolio Performance a prezzo secco** (senza cedole): rendimento per rischio e calo massimo sono penalizzati.
4. **Ruolo dedotto per i candidati** (azioni se r ≥ 0,5 con ACWI, obbligazioni se r ≥ 0,5 con Euro Aggregate): soglia
   convenzionale, mostrata come «(dedotto dai dati)».
5. I riferimenti `ACWI` e `EUROAGG` sono cercati per chiave nel codice: chi rinomina i riferimenti in `config.yaml`
   perde il confronto per ruolo. Va bene finché si usa il file di esempio.

## B. Visualizzazione e navigazione

| # | Problema | Stato |
|---|---|---|
| D1 | Il giudizio era sepolto sotto il profilo ESG (oltre una schermata di scroll). | ora subito sotto il titolo; ESG in una scheda dedicata, con l'etichetta SFDR accanto al titolo |
| D2 | Sei verdetti su 5 colonne: l'ultimo restava solo su una seconda riga. | griglia 3×2 |
| D3 | Intestazione fissa trasparente: il contenuto ci scorreva sotto sovrapponendosi. | sfondo pieno |
| D4 | Pulsante «Come si legge» troncato nelle colonne strette («ⓘ Come si…»). | etichetta breve «ⓘ Guida» dove serve |
| D5 | «Dipende» e «dati insufficienti» avevano lo stesso grigio. | dati insufficienti = bordo tratteggiato |
| D6 | In «Portafoglio» due selettori di periodo con opzioni e significato diversi. | rinominati e spiegati |
| D7 | Scheda «Confronto» con un solo titolo (solo un invito a inserirne altri). | compare solo con più titoli |
| D8 | «Portafoglio» faceva ~20 richieste a justETF a ogni caricamento. | solo cache, rete solo dal pulsante |
| D9 | Per azioni/BTP justETF risponde 404 e la richiesta si ripeteva a ogni clic; con rete giù, un timeout di 20 s a ogni clic. | cache negativa; nessun nuovo tentativo per 10 minuti |
| D10 | `use_container_width` è deprecato (scadenza 31/12/2025). | sostituito con `width="stretch"` |
| D11 | Gergo («Livello del test») e nessuna spiegazione del 99%. | «Prudenza dei test statistici» con aiuto |
| D12 | Errori di rete o ticker non valido = traceback. | messaggio chiaro che nomina il riferimento che manca |
| D13 | Navigazione a segmenti senza indirizzi. | `st.navigation` in alto, un indirizzo per pagina (`/valuta`, `/portafoglio`, `/mio-portafoglio`, `/guida`) |

Non toccato: i riquadri grigi alternati (scelta di stile tua; sono pesanti, ma rendono evidenti le sezioni).
Minori aperti: con più titoli in pagina gli ancoraggi `a-misure`/`a-beta` si ripetono (il clic sulle schede KPI va al primo);
`SUBJ` in `app.py` è uno stato globale di modulo: funziona perché lo script riparte a ogni interazione, ma è fragile.

## C. Esportabilità

- **Nessun dato personale nel codice**: portafoglio e percorso Portfolio Performance non sono più in un file da
  distribuire. `config.example.yaml` (portafoglio dimostrativo con ticker verificati) viene usato finché l'utente non salva il suo.
- **Pagina «Il mio portafoglio»**: tabella modificabile, ricerca dei ticker dagli ISIN, controlli (ISIN, pesi, nomi doppi,
  ticker mancanti), salvataggio in `portfolio.yaml`; non serve toccare file YAML.
- **Dati utente separati dal codice** (`STOCKCORR_HOME`): aggiornare l'app non cancella portafoglio, cronologia, cache.
- **Avvio senza competenze tecniche**: `start.command` (macOS), `start.sh`, `start.bat`, `Dockerfile`; creano l'ambiente da soli.
- **Dipendenze con limiti di versione**; `pytest` spostato in `requirements-dev.txt`; statistiche d'uso Streamlit disattivate.
- **`tools/make_package.py`**: zip a elenco bianco in `dist/`; verificato che non contenga config, portafoglio, cronologia, cache.
- README riscritto per un lettore nuovo (avvio, primi passi, come leggere il giudizio, fonti dati, privacy, problemi comuni).
- **Manca la licenza**: scegliere è una decisione tua (senza, nessuno è autorizzato a riusare il codice). Aggiungi `LICENSE`:
  il pacchetto lo include automaticamente.
- Le fonti dati (Yahoo non ufficiale, justETF letto dalla pagina) sono fragili e con termini d'uso propri: dichiarato nel README.
