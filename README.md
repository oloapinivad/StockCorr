# StockCorr

Strumento per decidere se un titolo ha senso nel **tuo** portafoglio. Scrivi un ISIN e ottieni, in quest'ordine:

1. **Il giudizio**: «Ha senso nel tuo portafoglio?», su cinque livelli (da «Non ha senso» a «Ha molto senso»),
   con i sei verdetti (i primi quattro formano la sintesi; rendimento per rischio e calo massimo sono contesto) e la verifica che regga su periodi diversi (1 anno, 3, 5, massimo).
2. **I numeri chiave**: volatilità, beta, sensibilità ai tassi, effetto sul rischio del portafoglio.
3. **I dettagli**: grafici di performance, correlazioni, beta, profilo ESG, confronto tra più titoli, matrice.

Ogni indicatore ha il pulsante **ⓘ Come si legge** (cosa misura, come si legge, limiti) e c'è una pagina **Guida**.
Interfaccia in italiano. Tutto gira sul tuo computer: nessun account, nessun server tuo.

> **Non è una consulenza finanziaria.** Sono misure statistiche sui rendimenti passati; non prevedono il futuro e non
> tengono conto di costi, tasse, orizzonte e scopo del titolo.

## Avvio rapido

Serve solo **Python 3.10 o superiore** ([python.org](https://www.python.org/downloads/)) e una connessione internet.

| Sistema | Come |
|---|---|
| macOS | doppio clic su `start.command` (la prima volta: tasto destro → Apri) |
| Linux | `./start.sh` |
| Windows | doppio clic su `start.bat` |
| Docker | `docker build -t stockcorr . && docker run -p 8501:8501 -v stockcorr-data:/data stockcorr` |

Il primo avvio crea l'ambiente e installa le librerie (qualche minuto), poi si apre il browser su
<http://localhost:8501>. Per chiudere: `Ctrl+C` nel terminale.

Installazione manuale: `python -m venv .venv`, attivalo, `pip install -r requirements.txt`, `streamlit run app.py`.

## Primi passi

1. Vedrai un **portafoglio di esempio** (avviso a sinistra). Vai in **Il mio portafoglio** e scegli la fonte: il tuo file di
   **Portfolio Performance** (lo legge soltanto, non lo modifica mai) oppure l'inserimento manuale (nome, ISIN, peso in %, classe).
   Per l'inserimento manuale il pulsante **Trova i ticker dagli ISIN** cerca la quotazione su Yahoo Finance; controllala, poi **Salva**.
2. **Cerca un titolo**: in alto «Trova candidati per categoria» (2-3 ETF per categoria, solo Borsa Italiana ETFplus, SFDR art. 8/9, patrimonio sopra soglia); sotto, incolla un ISIN (o un ticker Yahoo, anche più di uno separati da virgola) per il giudizio. Se un candidato promette, «In Interventi» lo manda al riequilibrio.
3. **Recap**: com'è fatto il portafoglio e come è cambiato; in fondo sovrapposizioni, contributo al rischio, ESG e matrice delle correlazioni.
4. **Interventi**: spunti per riequilibrarlo (vedi sotto).

Impostazioni avanzate (riferimenti, soglie, finestre) in `config.yaml`: copia `config.example.yaml`, che è commentato.

## Come funziona (immagini)

Le immagini usano un **portafoglio dimostrativo inventato** (sette ETF ESG/SRI, versamenti mensili, un piccolo fondo pensione), non dati reali di nessuno.
Per riprodurle: `python tools/make_demo.py` crea la cartella `demo/` (serve internet per i prezzi), poi
`STOCKCORR_HOME=demo streamlit run app.py`; `python tools/make_screenshots.py` rigenera le immagini in `docs/img/`.

### Cerca un titolo
Il giudizio su cinque livelli, i sei verdetti, la verifica su più periodi e i numeri chiave.

![Cerca un titolo: giudizio, verdetti e numeri chiave](docs/img/valuta-giudizio.png)

### Recap
Valore, versato e rendimento nel tempo del portafoglio reale (da Portfolio Performance).

![Recap: valore nel tempo](docs/img/recap-valore.png)

Composizione per classe, area geografica, rischio 1-7, strumento, tipo di emittente o gestore, oggi e nel tempo.

![Recap: composizione](docs/img/recap-composizione.png)

Quanto ogni posizione contribuisce al rischio del portafoglio.

![Recap: contributo al rischio](docs/img/recap-rischio.png)

### Interventi
Pochi controlli: **quota azionaria obiettivo** (azioni contro obbligazioni, in percentuale; parte dal peso di oggi), esposizione all'«onda AI», liquidità, posizioni da non vendere. Le ultime scelte restano memorizzate
(`interventi.yaml`); le opzioni avanzate (scenari, costi, tetti, ESG, strumenti nuovi) stanno nel riquadro apposito.

![Interventi: controlli](docs/img/interventi-controlli.png)

Il calcolo propone le operazioni (verde = aumenta, rosso = diminuisce, viola = nuovo acquisto), evita i doppioni (correlazione sopra la soglia),
rispetta ESG, minimo di 2.000 € per operazione e costi, e mostra il prima/dopo. Sono **spunti algebrici basati su rendimenti passati e scenari ipotetici**, non consigli.

![Interventi: risultato](docs/img/interventi-risultato.png)

#### Monitor dai massimi (liquidità sui cali)
Un interruttore nella scheda «Che portafoglio vuoi?» (**Segui il monitor dai massimi per la liquidità**, spento di default) fa comparire sotto la scheda «Monitor dai massimi»:
di quanto è sceso l'azionario mondiale (`equity_reference`, di solito ACWI) dal suo massimo e quanta liquidità investire secondo **gradini decisi a freddo**.

- **Gradini**: ad esempio −7 / −12 / −20 / −30% sbloccano il 20 / 25 / 25 / 30% della liquidità spendibile (conto + monetario meno la **riserva intoccabile**, `reserve_eur`). La scheda dice quanto investire ora, anche come % della liquidità.
- **Si aggiorna da solo con Portfolio Performance**: quanto hai già investito dall'inizio del calo si legge dalle operazioni di PP, quindi dopo aver registrato gli acquisti la liquidità scende e l'importo da investire si ricalcola.
- **Acceso**, la liquidità finale di Interventi si imposta da sola (non sotto la riserva) e, se vuoi, le azioni salgono di pari importo; il calcolo decide poi *cosa* comprare nei vincoli ESG, TER e tetti. **Spento**, il monitor è solo informativo.
- **Regole** (gradini, quote, riserva, riarmo, tetto per posizione, fascia) modificabili in un riquadro della scheda «Che portafoglio vuoi?»; i valori fissi stanno nella sezione `monitor:` di `config.yaml`.
- **Vendite**: solo ribilanciamento. Il target azionario è il cursore «quota azionaria obiettivo» (più gli acquisti dai massimi), le obbligazioni sono il resto dopo liquidità e oro. Prima di vendere si usano versamenti e liquidità.
- **Prova storica**: confronta i gradini con «tutto subito». In un mercato che sale, aspettare di solito rende meno: il pregio è la disciplina, non un rendimento in più.

Non è un'indicazione di mercato né consulenza: il calo dal massimo non dice se continuerà.

## Più utenti (profili)

Ogni utente ha la sua cartella in `profili/<nome>/` (non va su git) con configurazione, portafoglio, cache e scelte. In cima all'app il selettore **Utente** passa
dall'uno all'altro; l'app si apre sull'ultimo usato. Un nuovo utente:

```bash
.venv/bin/python tools/new_profile.py anna "/percorso/Lista titoli.xls" --cash 5000
./start.sh anna        # facoltativo: apre direttamente su quell'utente
```

Cambiando utente l'app ricarica i suoi dati: non tenere due schede del browser su utenti diversi usate insieme (per lavorare in parallelo avvia due `./start.sh`).
Se hai già dati nella cartella del progetto (config.yaml, portfolio.yaml, cache/...) spostali in `profili/<nome>/` e comparirà il tuo utente.

Chi non usa Portfolio Performance può partire dall'elenco titoli del broker (`.xls` o `.xlsx`, esportazione «Lista titoli»): l'app ne ricava posizioni,
pesi e controvalori, i prezzi storici da Yahoo e le classificazioni dal nome e da justETF. È una **fotografia di oggi**: «Recap» mostra valore, composizione e
rischio attuali (niente rendimento nel tempo, versato o anno per anno) e «Interventi» funziona senza il monitor dai massimi. I titoli senza quotazione
utilizzabile (BTP) contano nel valore ma restano fermi. Le classificazioni sono approssimate: si correggono in `profili/<nome>/classificazione.yaml`
(`ISIN: {kind: Azione/Europa, regione: ..., rischio: 4, tipo: ..., sostenibilita: B, nome: ...}`) e i ticker in `isin_map.yaml`. Per aggiornare il portafoglio
si sostituisce `titoli.xls` con una nuova esportazione. Serve `xlrd` (già nei requisiti). Dell'elenco titoli escono solo ISIN e ticker, verso Yahoo e justETF.

## Come si legge il giudizio

Sei verdetti, ciascuno da −2 a +2. La sintesi è la media dei **primi quattro**; gli ultimi due guardano solo al passato e sono mostrati come contesto:
**diversificazione** (correlazione con il portafoglio), **sovrapposizione** (correlazione con la singola posizione più
simile), **rischio del portafoglio** (effetto sulla volatilità con il 5% del titolo), **ribassi azionari**
(quanto segue l'azionario quando scende), **rendimento per rischio** e **calo massimo**.
Per azioni e obbligazioni il confronto è con il riferimento della loro classe (ACWI / Euro Aggregate), non con
l'intero portafoglio. La regola di ogni verdetto compare passando il mouse sulla scheda.

Attenzione a due cose, entrambe segnalate dall'app:
- **Rendimento per rischio e calo massimo guardano il passato** e non entrano nella sintesi (il periodo di default è 3 anni). La riga
  «Lo stesso giudizio su altri periodi» mostra se il giudizio è stabile; se cambia molto, non fidarti della sintesi.
- Un titolo che **duplica** una posizione che hai già (correlazione ≥ soglia, 0,80 di default) non può ottenere più
  di «Poco sensato», qualunque sia il resto.

## Criterio ESG

Lo strumento nasce per un portafoglio **ESG/SRI e fossil free**: i riferimenti predefiniti sono indici SRI e ogni
titolo mostra l'etichetta **SFDR art. 8/9**, TER e composizione (paesi, settori, prime partecipazioni), più i rating
ESG che annoti in `esg.yaml`. L'etichetta SFDR dichiara che il prodotto considera criteri ESG, ma **non** è un punteggio
e non garantisce l'assenza di combustibili fossili: controlla composizione e rating. Il criterio è informativo, non
entra nella sintesi «Ha senso nel tuo portafoglio?». Se il tuo vincolo è diverso, cambia riferimenti e portafoglio in `config.yaml`.

## Dati e privacy

- Prezzi: **Yahoo Finance** (libreria `yfinance`, prezzi in euro con dividendi reinvestiti). Scheda dei fondi
  (SFDR, TER, composizione): pagina pubblica di **justETF**, letta con cache di 30 giorni. Sono fonti gratuite e non
  ufficiali: possono cambiare o fermarsi; l'app lo segnala invece di inventare dati. Rispetta i loro termini d'uso.
- Rating ESG (MSCI, Sustainalytics, Morningstar): non esistono fonti gratuite; si annotano a mano in `esg.yaml`
  (modello: `esg.example.yaml`).
- Verso internet partono solo le richieste di prezzi e ricerca ISIN. Il tuo portafoglio **non** viene inviato a nessuno.
- Titoli senza ticker Yahoo (es. BTP): si possono leggere dal file di [Portfolio Performance](https://www.portfolio-performance.info/)
  (`portfolio_performance_file` in `config.yaml`; il file è solo letto).

I tuoi dati stanno accanto all'app: `config.yaml`, `portfolio.yaml`, `esg.yaml`, `isin_map.yaml`, `history.json`, `cache/`.
Con la variabile `STOCKCORR_HOME=/percorso` li tieni altrove (è ciò che fa Docker con `/data`).

## Metodo (non cambiarlo alla leggera)

Prezzi in EUR su quotazioni europee; rendimenti logaritmici; storico e 2 anni settimanali (venerdì), 6 mesi giornalieri.
La settimana in corso, se non è finita, non entra nei calcoli. Test bilaterale (99% di default; 95% dalla barra
laterale): una correlazione non significativa va letta come zero. Con meno di 52 settimane di storia il titolo non va
valutato. Portafoglio ribilanciato ogni giorno, pesi rinormalizzati sui titoli con dati. Dettagli e limiti di ogni
indicatore nella pagina **Guida**.

## Da terminale

```bash
python -m corrtool IE00BJ5JNZ06                    # un titolo
python -m corrtool IE00BJ5JNZ06 FR0010754200       # più titoli
python -m corrtool IE00BJ5JNZ06 --ticker CBUF.DE   # forza la quotazione
```

## Se qualcosa non va

| Sintomo | Causa probabile |
|---|---|
| «Non riesco a caricare i prezzi…» | niente internet, oppure un ticker non esiste più: controllalo in «Il mio portafoglio» |
| «Nessuna quotazione trovata» | Yahoo non conosce l'ISIN: scrivi direttamente il ticker (es. `IEAG.MI`) |
| Dati vecchi | premi «Riscarica tutti i prezzi» in «Il mio portafoglio» (la cache dura 20 ore) |
| Il titolo non viene valutato | meno di 52 settimane di storia |
| «già nel tuo portafoglio» | è una tua posizione: usa «Valuta a ritroso», che la confronta con il portafoglio senza di lei |

## Sviluppo

```bash
pip install -r requirements-dev.txt && pytest -q          # test senza rete
python tools/smoke_pages.py interventi                    # carica una pagina con i tuoi dati (senza eccezioni né st.error)
python tools/make_package.py                              # dist/StockCorr-<data>.zip da condividere
```

Il pacchetto contiene solo il codice (elenco bianco): mai il tuo portafoglio, la cronologia o la cache.
Struttura e scelte di progetto: `CLAUDE.md`. Esito della revisione del codice: `AUDIT.md`.
