# CLAUDE.md – StockCorr

Strumento personale di Paolo (investitore privato italiano) per valutare nuovi titoli rispetto al suo
portafoglio. Interfaccia e testi in italiano. Vincolo del portafoglio: ESG/SRI, fossil free.

## Criterio ESG (parte del progetto)
Il portafoglio di riferimento segue un vincolo **ESG/SRI, fossil free**. Per questo i riferimenti di default sono
indici SRI (es. ACWI SRI), la scheda di ogni titolo mostra l'etichetta SFDR art. 8/9 (justETF), TER e composizione,
e i rating MSCI / Sustainalytics / Morningstar si annotano in `esg.yaml`. L'etichetta SFDR non è un punteggio e non
garantisce l'esclusione dei fossili: la verifica va fatta sulla composizione e sui rating. Il criterio oggi è
informativo (non entra nella sintesi del giudizio); non rimuoverlo né nasconderlo senza chiedere.

## Struttura
- Configurazione e dati utente: `config.yaml` (riferimenti, parametri, `cash`, portafoglio iniziale) se esiste, altrimenti
  `config.example.yaml` (portafoglio dimostrativo, `is_example()`); `portfolio.yaml` (scritto dalla pagina «Il mio portafoglio»,
  `save_portfolio`/`validate_portfolio`) ha la precedenza sul portafoglio di config.yaml. Tutti i dati utente (config, portfolio,
  isin_map, esg.yaml, history.json, cache/) stanno in `DATA` = `$STOCKCORR_HOME` o cartella del progetto (`corrtool/config.py`).
  `config_signature()` è la chiave che invalida le cache Streamlit quando l'utente cambia questi file.
  Ogni posizione ha `asset_class` (azioni | obbligazioni | altro) che raggruppa le matrici.
  La liquidità per lo Sharpe è `cash:` (default XEON.MI), caricata in `refs["CASH"]` senza etichetta: non è un riferimento di correlazione.
- `corrtool/prices.py`: Yahoo via yfinance con cache CSV in `cache/prices/`; lettore XML di Portfolio
  Performance (prezzi × 10^8, si legge SOLO, mai scrivere su quel file).
- `corrtool/resolve.py`: ISIN → ticker (ricerca Yahoo poco affidabile, vedi docstring); scelte salvate in `isin_map.yaml`.
- `corrtool/stats.py`: rendimenti, correlazione con test t e intervallo di Fisher, beta, portafoglio, effetto sulla volatilità.
- `corrtool/evaluate.py`: `evaluate()` produce un `Report`; `Report.reading()` è la lettura automatica.
- `corrtool/redundancy.py`: analisi del portafoglio: coppie con correlazione >= soglia (`analysis.redundancy_threshold`,
  default 0,8, significative) e candidato da rivedere = posizione di peso minore; niente rete.
- `corrtool/stats.py` comprende anche: `beta_ci` (beta con IC, R², rischio proprio), `beta_split` (ribassi/rialzi),
  `beta_joint` (azioni+tassi), `risk_contributions` (quota di varianza e beta verso portafoglio per posizione),
  `perf_stats`/`aligned_window`/`rebased`/`capture` (performance a confronto, calo massimo, Sharpe vs XEON).
- Esposizione al cambio EUR/USD: `prices.usd_in_eur()` = 1/`EURUSD=X` (sale se il dollaro si rafforza), caricato in `refs[FX_KEY]` senza etichetta (come la liquidità: non è un riferimento di correlazione; senza rete manca e la UI lo salta). `Report.beta_fx` = beta semplice dei rendimenti settimanali in EUR verso quel fattore (`~1` = USD non coperto, `~0` = coperto o in EUR: misura l'esposizione vista nei dati, non quella dichiarata, e comprende il modo in cui il dollaro si è mosso con i mercati). `stats.fx_exposure` = tabella per posizione + beta del portafoglio intero (serie ribilanciata, non somma dei beta); mostrata in «Recap» (sezione «Esposizione al dollaro», sezione `cambio` di `portfolio_analysis`), nella scheda Beta e come linea «Dollaro in €» in «Performance a confronto» (solo contesto: fuori da misure, giudizio e cattura). Non entra negli scenari di «Interventi» né nella funzione obiettivo. Test in `tests/test_fx.py`.
- `corrtool/glossary.py`: spiegazione di OGNI indicatore (cosa misura, come si legge, attenzione) + letture dinamiche.
  Un nuovo indicatore in UI va aggiunto qui (`TERMS`) e collegato al pulsante «Come si legge» (`C.section(..., [chiavi])`).
- `corrtool/quickview.py`: «Colpo d'occhio»: 6 verdetti su 5 livelli (−2..+2); la sintesi usa i 4 strutturali, rendimento per rischio e calo massimo sono solo contesto (`CONTEXT_LABELS`); periodo di default 3 anni, tra cui «Sovrapposizione» (correlazione più alta con una singola posizione, `S.overlaps`; oltre `redundancy_threshold` = warning in `overlap_alert` e sintesi al massimo «Poco sensato»). La correlazione con il portafoglio intero pesa al massimo −1. Giudizio PER RUOLO: rischio, ribassi, rendimento per rischio e calo massimo di azioni/obbligazioni si confrontano con il riferimento della classe (ACWI / Euro Aggregate; `role_info` in `app.py`; per i candidati il ruolo è dedotto dalla correlazione), la sovrapposizione conta solo con posizioni di peso uguale o maggiore (`overlap_pool`). Se cambia la regola dei verdetti incrementare `VERDICT_VERSION` (cache dei colori) con soglie dichiarate in `rule`, più
  `summarize()` (media → «Non ha senso» … «Ha molto senso»). Cambiare le soglie qui e aggiornare il test.
- `corrtool/etfinfo.py`: scheda ETF da justETF (SFDR, TER, n. titoli, top 10, paesi, settori), cache in `cache/esg/`. TrackInsight non è usabile (SPA con protezione anti-bot).
- `corrtool/esg.py`: profilo ESG. SFDR (art. 8/9) letto dalla pagina pubblica justETF con cache in `cache/esg/`; rating MSCI/Sustainalytics/Morningstar
  inseriti a mano in `esg.yaml` (chiave ISIN), nessuna API gratuita. Mostrato in `esg_panel` (pagina posizione) e nella tabella ESG di «Portafoglio».
- `corrtool/history.py`: ultimi 20 titoli valutati in `history.json` (mostrati come pulsanti sopra il campo ISIN di «Valuta un titolo»).
- Leggibilità: testi grigi MUTED/FAINT in `ui/theme.py` hanno contrasto >= 4,5:1 anche sui box grigi; font minimo 12px (HTML) e 11px (grafici).
- `ui/`: `theme.py` (palette, CSS, scala colori), `components.py` (KPI, tabelle HTML, barra IC, spiegazioni),
  `charts.py` (Plotly). `app.py` ha le pagine: Valuta un titolo (Panoramica, Correlazioni, Beta e rischio,
  Confronto, Matrice), Recap, Interventi, Il mio portafoglio, Guida.
- Validazione a ritroso: in «Portafoglio» ogni posizione è un pulsante (`st.session_state.pos`) che apre `page_position()`:
  la posizione è valutata con le stesse schede di «Valuta un titolo» contro il portafoglio SENZA di lei
  (`S.portfolio_without`, pesi rinormalizzati). `SUBJ`/`subj()` in `app.py` forniscono la serie del soggetto.
- Schede KPI cliccabili: `C.kpis` accetta una destinazione (`"ancora"` o `("scheda", "ancora")`), `C.section(..., anchor=)` crea
  l'ancora, `C.enable_links()` installa il gestore JS (cambia scheda e scorre). Periodo del giudizio condiviso: `st.session_state.vperiod`.
- Pagina «Recap» (`ui/recap_page.py`, grafici in `ui/recap_charts.py`): portafoglio REALE da Portfolio Performance, non da config.
  `corrtool/ppdata.py` legge l'XML (SOLO lettura; risolve i riferimenti XStream relativi, quote ×1e8, importi ×1e2): titoli, prezzi,
  operazioni, movimenti di conto, tassonomie (Kind, Regioni, Rischio 1-7, Tipo di Titolo, Obbligazione); ricostruisce quote e valore
  giorno per giorno (`total_series`: valore, versato netto, TWR). Il lato contanti di acquisti/vendite si ricava dalle operazioni
  titoli (nell'XML è un `crossEntry` annidato). I saldi sono quelli di PP (somma dei movimenti, possono essere negativi se gli acquisti precedono i versamenti); niente versamenti impliciti
  (provato: gonfiavano la liquidità di ~14,7k €). `corrtool/recap.py`: esposizioni nel tempo per classe/area/rischio/strumento/emittente (euro per etichetta,
  somma = valore totale; la liquidità è un'etichetta a sé), rischio medio 1-7, `perf_summary` (TWR da quando il valore supera 5.000 €),
  `yearly_table`, `concentration`, `project` (scenario, non previsione). Le tassonomie PP sono quelle ATTUALI applicate al passato.
  «Tipo di emittente» (Governativi, Societarie, Banche, Utilities, Energia, Consumi, Azioni diversificate...) = settore dal nome
  (`SECTOR_RULES`) poi classe dalla tassonomia Kind; «Gestore» = regole sul nome (`ISSUER_RULES`); estendibili in `recap.yaml`
  (`tipi:` e `issuers:`, {parola: etichetta}). Conti col nome «perseo/pension/previdenz» (`PENSION_RE`) sono il Fondo pensione,
  patrimonio a parte (saldo dei versamenti, senza rendimento: PP non ha i prezzi), mai liquidità. Perseo Sirio è un fondo pensione
  integrativo bilanciato dinamico 70% azioni / 30% obbligazioni (`PENSION_MIX`, `fondo_pensione` in recap.yaml): l'interruttore «Scomponi il
  fondo pensione» lo ripartisce nelle viste per classe e tipo di emittente. È italiano e gestore di se stesso (`PENS_AS`): in «Gestore»
  è «Fondo Perseo Sirio», in «Area geografica» «Fondo pensione (Italia)» (domicilio, non dove investe). Test in `tests/test_recap.py` con un XML finto.
- Più utenti (profili): UN UTENTE = UNA CARTELLA `profili/<nome>/` (git-ignorata) con config.yaml, portfolio.yaml, isin_map, esg, history, candidati, interventi, cache... (`STOCKCORR_HOME`, `DATA` in `corrtool/config.py`). Il selettore «Utente» in cima alla pagina (`components.profile_selector`, compare con più di un profilo) cambia utente senza riavviare: `profiles.py` (fuori da corrtool/ui, mai ricaricato) è chiamato in cima ad `app.py` PRIMA degli import (`profiles.sync(st.session_state)`): imposta `STOCKCORR_HOME`, toglie `corrtool.*`/`ui.*` da `sys.modules` (DATA è fissata all'import), svuota `st.cache_data` e lo stato della sessione. L'ultimo utente si ricorda in `profili/.ultimo`; `./start.sh <nome>` apre su quell'utente. Limite: i moduli sono del processo, due schede su utenti diversi non vanno usate insieme (per il parallelo due processi). `STOCKCORR_HOME` fuori da `profili/` (Docker, demo) = utente unico senza selettore; senza cartelle in `profili/` i dati stanno nella cartella del progetto (installazione nuova). Si crea con `tools/new_profile.py <nome> <file.xls> [--cash N]`. Test in `tests/test_profiles.py`.
  Utente senza Portfolio Performance = elenco titoli del broker (.xls/.xlsx, esportazione «Lista titoli»): `portfolio_performance_file` punta al file Excel e `load_pp` (`BROKER_EXT`) lo rimanda a `corrtool/snapshot.py` → `PPData` con `snapshot=True`
  (`corrtool/broker_xls.py` legge numeri/date all'italiana; il file è solo letto). È una FOTOGRAFIA: un acquisto fittizio per titolo al costo di carico il giorno prima, nessuna operazione, versato, TWR o liquidità (si indica `cash_eur` nel config del profilo).
  Prezzi: ticker Yahoo da `isin_map.yaml` (profilo, più quello principale come ripiego) o risolto da `snapshot.resolve_tickers` (EUR/USD/GBP/CHF, convertiti con `prices.to_eur`); l'ultimo prezzo è quello del file. BTP e titoli senza quotazione: solo ultimo prezzo.
  Classificazioni (Kind, Regioni, Rischio, Tipo, Sostenibilità, Obbligazione) non sono nel file: `snapshot.classify` (regole sul nome + justETF per SRRI e SFDR), poi `snapshot_seed` (PP di riferimento) poi `classificazione.yaml` del profilo, che vince. Sono approssimazioni: correggerle lì.
  In UI: «Recap» usa `render_snapshot` (valore, composizione di oggi, rischio, posizioni con utile dichiarato dal broker; niente nel tempo/anno per anno/proiezione); «Interventi» senza monitor dai massimi (servono le operazioni). In `build_universe` i titoli senza storia vera hanno `meta["proxy"]=True`: rendimenti = media dei simili (valgono per volatilità e scenari), ESCLUSI da sovrapposizione/doppioni (correlazioni fittizie ~1), bloccati e non acquistabili di default (`_fixed`). Test in `tests/test_snapshot.py`.
- Pagina «Interventi» (`ui/optimize_page.py`, motore in `corrtool/optimize.py`): spunti algebrici per riequilibrare il portafoglio REALE (PP).
  `build_universe` = posizioni in portafoglio (no fondo pensione) + liquidità + ETF/fondi di PP non detenuti con prezzi aggiornati (candidati; niente azioni singole),
  ultime 156 settimane, covarianza resa semidefinita positiva; storie corte completate con la media dei titoli simili. `optimize(U, Params)`: prima un LP
  (HiGHS) verifica che i vincoli ammettano soluzione e dà il punto di partenza (se no `_diagnose` dice quale vincolo blocca), poi SLSQP minimizza
  (1−t)·varianza + t·sovrapposizione + penalità di scostamento dal portafoglio attuale. Vincoli: quota azionaria (anche la parte azionaria dei fondi misti), monetario,
  tetto per posizione (una posizione già sopra non è costretta a scendere), rotazione massima Σ|Δw|, ESG (i «non ESG» non entrano; i «non valutati» non aumentano
  salvo scelta), tetto al beta verso il Nasdaq-100 (proxy bolla AI), posizioni da non vendere (default BTP: il peso non scende ma può salire) e «Titoli che non si possono comprare» (`Params.nobuy`, default BTP: il peso non sale, mai proposti, nemmeno come alternative), niente micro-operazioni (<0,5%). Nessun rendimento atteso.
  Acquisti nuovi solo su Borsa Italiana (ETFplus): i candidati devono avere ticker Yahoo «.MI» (`is_etfplus`, interruttore «iv_mi» in Opzioni avanzate, default acceso; le posizioni già detenute non sono filtrate). Candidati esterni a PP in `corrtool/external.py` (lista verificata il 14/12/2026 + `candidati.yaml` opzionale): ammessi solo se justETF dice SFDR art. 8/9, quotati in EUR su Yahoo con >= 104 settimane;
  fondi < 50 mln € segnalati e fuori dalla selezione di default. `etfinfo.parse` legge anche `srri` (KID). Scenari macro (`SCENARIOS`, `scenario_impacts`): 5 shock su 5 riferimenti + dollaro in euro (fattore `usd` da Yahoo EURUSD=X, facoltativo; la bolla AI ha rifugio parziale: tassi +4%, dollaro +5%; i fondi obbligazionari non hanno beta sul Nasdaq) (azioni mondiali SRI, Nasdaq-100 come eccesso sul mercato,
  governativi euro 3-5a, oro, materie prime), beta multipli ridge sui rendimenti settimanali; ipotesi illustrative, effetto lineare.
  Le scelte (cursori, «Posizioni da non vendere», strumenti nuovi) si ricordano in `interventi.yaml` (dati utente, ignorato da git; «Torna al portafoglio attuale» le azzera). In pagina restano in primo piano aggressività, esposizione AI, liquidità e posizioni da non vendere; il resto è in «Opzioni avanzate». Niente cursore rischio↔sovrapposizione: l'obiettivo fisso penalizza i doppioni (`Params.pair_threshold` = `redundancy_threshold`, default 0,75; penalità graduata sulla parte doppia ≈ min(w_i,w_j), così il titolo-cardine non viene smantellato; `pair_weight`; interruttore in pagina); `duplicates()` per le metriche, mostrate sotto la tabella delle operazioni). Minimo 2.000 € per operazione e per posizione (`min_eur`); `cash_drag` (2%) fa spendere prima la liquidità del monetario. Niente profili con nome: punto di partenza = portafoglio attuale (`_reset`), due selettori neutri: «Aggressività» (quota azionaria ±20 punti rispetto a oggi, corridoio ±2) ed
  «Esposizione all'onda AI» (30-150% del beta verso il Nasdaq-100 di oggi, banda ±10%, `nq_floor`/`nq_cap`; disattivabile). Funzione costo = (1−σ)·[(1−t)·varianza + t·sovrapposizione]
  + σ·media pesata del QUADRATO della perdita nei 5 scenari (`_shortfall`, `scen_probs` default `DEFAULT_PROBS`, i guadagni non contano) + penalità di scostamento; σ = «peso degli scenari» (default 50%).
  Costi: `meta["ter"]` (justETF via `etfinfo`, override in `costi.yaml` {ISIN: % annuo}; liquidità, BTP e azioni singole = 0, NaN = ignoto, conta 0 e viene segnalato),
  `metrics["ter"]` = TER ponderato; vincolo opzionale «il TER non deve aumentare» (`ter_cap`); nell'obiettivo `cost_weight`·(100·TER + 3·Σ|Δw|·trade_cost/0,1%) (slider «Attenzione ai costi», default 30% → 0,18);
  costo in euro delle operazioni in `trades.attrs["costo_operazioni"]` (default 0,19% per euro negoziato = costo reale delle operazioni di Paolo). Evita scambi inutili (es. liquidità ↔ monetario). Colonna «Perché» della tabella operazioni = `explain_trades` (schema `REASONS`: Doppione, Anticorrelazione, Volatilità, Scenari, Quota, Costo, Nuovo; max 3 per operazione, solo spiegazioni dei numeri, mai rendimenti attesi).
  Shock dell'oro prudenti (oro salito molto, nel campione segue le azioni): 0% bolla, +3% recessione, 0% stagflazione, +2% disinflazione, −5% crescita. `scenario_coherence` confronta gli shock con la storia (beta sul mercato, residuo a 6 mesi); i tassi risultano oltre la storia recente (stress voluti). Test di coerenza in `tests/test_optimize.py`.
  Attenzione: i risultati (es. più oro) dipendono dagli shock ipotetici di `SCENARIOS`. ESG da tassonomia PP «Sustainability» (A/B ok, C no, Bond/ETC neutro; ETC su materie prime/energia = non valutato, non aumenta: includono petrolio e gas). Test in `tests/test_optimize.py` (universo sintetico). Confidenza delle operazioni: `stability()` = bootstrap a blocchi (`resample`, 30 prove) → quota di prove con stessa direzione (alta ≥80%, media 50-79%, bassa <50%); `alternatives()` propone per gli acquisti dubbi uno strumento della stessa classe più robusto. `tipo="riferimento"` = ETF PP non ETFplus tenuto solo come fattore degli scenari (non acquistabile): senza di lui gli scenari si spengono. Tetto alle obbligazioni in dollari non coperte (`usd_cap` 10%, `is_usd_bond`: nome con «$»/«USD» senza «hedged») e aumento massimo per posizione (`max_increase`, 5 punti; default None nel motore, 5% in pagina). Tetto 5% (`narrow_cap`) a azioni singole/ETF settoriali; «da non vendere» può ancora salire.
- Monitor dai massimi (`corrtool/monitor.py`, vista `ui/monitor_view.py`, scheda in «Interventi»; config in `monitor:` di config.yaml): calo dal massimo di `equity_reference` (ACWI),
  «episodio» = dall'ultimo giorno entro `rearm` punti dal massimo; gradini `levels`/`shares` (quote cumulate) sulla liquidità spendibile = conto + monetario − `reserve_eur` (5.000 €, intoccabile).
  Importo da investire = quota cumulata × (spendibile + già investito nell'episodio) − già investito; il «già investito» si legge dalle operazioni PP (acquisti − vendite di titoli non monetari), quindi niente stato salvato.
  Regole (gradini, riserva, riarmo, tetto, fascia) modificabili in un expander della scheda «1 · Che portafoglio vuoi?» (sempre, anche con il flag spento; solo sessione; default da config.yaml). UN SOLO selettore per il target di classe: «Aggressività» = quota azionaria OBIETTIVO assoluta (`iv_eq`, %; i vecchi salvataggi `iv_delta` si convertono); il monitor usa azioni = `iv_eq` (+ acquisti dai massimi), obbligazioni = il resto dopo liquidità e oro (nessun `targets:` in config).
  Scheda dopo i cursori di Interventi (non in cima, solo con il flag acceso): `monitor_view.prepare()` calcola tutto senza disegnare (PRIMA dei cursori), `card()` la disegna dopo; KPI in breve (calo, gradini, «da investire ora» con % della liquidità spendibile, liquidità dopo) e dettagli in un expander con schede Grafico/Ribilanciamento/Prova storica. Regole come testi («7, 12, 20, 30») e numeri in `st.session_state` (`KEEP`, ripristinati da `_keepalive` quando si cambia pagina).
  Flag «Segui il monitor dai massimi per la liquidità» (`iv_follow`, nella scheda «1 · Che portafoglio vuoi?», default spento, ricordato in `interventi.yaml`; la scheda del monitor compare SOLO con il flag acceso): `follow_settings()` imposta `iv_mon` (liquidità dopo, non sotto la riserva) e, con «e alza le azioni di pari importo» (`iv_follow_eq`, default sì), l'obiettivo azionario diventa oggi + importo da investire (`follow["extra"]`, non sovrascrive `iv_eq`: il cursore vale quando non c'è nulla da investire); i cursori interessati sono bloccati. Spento = solo informativo (si legge la %). Si aggiorna da solo con PP (liquidità e «già investito» dalle operazioni). Target azioni dei segnali dinamico: `iv_eq` + (già investito + da investire)/patrimonio (`equity_uplift`); se restano sopra c'è «Porta il target azioni al peso attuale» (imposta `iv_eq`). Il calcolo decide COSA comprare. Vendite = solo ribilanciamento (`rebalance_signals`: classi fuori dal target dei cursori ± `band`, posizioni sopra `max_position`).
  Obbligazioni: nessun gradino (calano per i tassi, non per panico). `backtest()` confronta gradini e tutto subito (di solito aspettare rende meno: lo dice l'UI). Test in `tests/test_monitor.py`; `tools/smoke_pages.py` prova le pagine senza eccezioni né `st.error`.
- Portafoglio unico (PP): `corrtool/ppportfolio.py` legge da PP le posizioni (titoli con quote > 0, fondo pensione escluso, peso = valore/valore dei titoli, prezzi PP per ISIN, `asset_class` dal Kind)
  e `load_config()` le mette in `cfg.portfolio` quando `portfolio_source` è "pp" (default se il file PP c'è e si legge; altrimenti "manuale" = config.yaml/portfolio.yaml). Si cambia in «Il mio portafoglio»
  (`set_portfolio_source`). `config_signature()` include la data del file PP. Titoli PP senza ISIN sono esclusi con avviso. Valuta un titolo, Recap e Interventi usano quindi lo stesso portafoglio.
- La pagina «Portafoglio» non c'è più: `portfolio_analysis(sections)` in `app.py` rende le sezioni posizioni/rischio/esg/matrice in fondo a «Recap» (cliccando una posizione si apre `page_position`, con «← Torna al Recap»)
  e la sezione «Candidati da rivedere» (sovrapposizioni) in fondo a «Interventi». «Valuta un titolo» ha il riquadro «Usalo in Interventi» (`candidate_box`): aggiunge il titolo a `candidati.yaml`
  (`external.add_candidate`) solo se `external.load` lo ammette (SFDR art. 8/9, EUR, >= 104 settimane); in Interventi c'è l'elenco «Candidati aggiunti da te» con «Rimuovi».
- «Cerca un titolo» (ex Valuta un titolo, `/valuta`) ha in cima «Trova candidati per categoria» (`ui/search_page.py`, `corrtool/screener.py`): 2-3 ETF per categoria,
  solo ETFplus (lista COMPLETA Borsa Italiana, solo righe MIC ETFP — il filtro SFDR di BI è parziale e non si usa, SFDR/patrimonio/TER da justETF —; scheda per ISIN solo sui finalisti: ticker `<codice>.MI`, MIC ETFP; la «Valuta di Denominazione» della scheda è quella del fondo, NON di quotazione: la valuta di quotazione si legge da Yahoo sui finalisti, EUR oppure USD convertito con EURUSD=X in `prices.to_eur`; cache 3/14 giorni in `cache/screener/`),
  patrimonio justETF >= soglia (100 mln €), storia Yahoo >= 104 settimane, ordinati per patrimonio (mai per rendimento). Categorie = regole regex su nome/benchmark in
  `CATEGORIES` (la più specifica vince: Salute, Bassa volatilità, Value, Dividendi... prima di Azioni mondiali), estendibili da UI o in `categorie.yaml`. Molte schede BI non hanno
  «Stile Benchmark»: classe dedotta dal nome (`klass_of`). La scheda BI si apre con `scheda/<ISIN>.html` solo per ETFplus; altri MIC (XPAR, XAMS...) sono altre borse Euronext e vengono scartati. Prima esecuzione ~90 s (justETF su ~1500 ETF), poi cache. «Valuta» compila `q_raw`, «In Interventi» usa `external.add_candidate`.
- `corrtool/cli.py`: `python -m corrtool ISIN ...`
- `app.py`: app Streamlit con `st.navigation(position="top")`: pagine Valuta un titolo (`/valuta`), Portafoglio, Il mio
  portafoglio (editor), Guida. Struttura top-down: `summary_block()` = giudizio (sintesi + 6 verdetti + `stability_strip`
  sui 4 periodi) + numeri chiave; sotto, le schede Grafici / Correlazioni / Beta / Profilo ESG / Confronto (solo con più titoli) / Matrice.
  **`judge()` è l'unica funzione che calcola il giudizio** (usata da scheda, posizioni a ritroso, colori del portafoglio): non
  duplicare la logica. Un titolo già in portafoglio non si valuta come candidato (correlazione con se stesso): rimanda alla valutazione a ritroso.
  I parametri di analisi nella barra valgono per la sessione; i default sono in `config.yaml`.
  Tema chiaro pastello in `.streamlit/config.toml` (riavviare Streamlit se cambia); scala colori `SCALE` in `app.py`:
  verde acqua (r<0), crema (0), giallo/albicocca/rosa/malva (r>0).
- `tests/`: test senza rete (dati sintetici, PP finto, ricerca simulata). Tenerli senza rete. `tests/test_audit.py` copre coerenza dei giudizi, settimana incompleta e configurazione portabile.
- Distribuzione: `tools/make_package.py` (zip a elenco bianco, nessun dato personale); `start.sh|command|bat`, `Dockerfile`. Dopo modifiche ai file
  da distribuire, aggiornare l'elenco in `tools/make_package.py`.

## Scelte di metodo (non cambiarle senza chiedere)
- Prezzi in EUR, quotazioni europee. Rendimenti logaritmici.
- La settimana in corso (venerdì nel futuro) non entra nei rendimenti settimanali (`stats.weekly_returns`).
- Storico totale e 2 anni: settimanali (W-FRI). 6 mesi: giornalieri, allineati sulle date comuni.
- Test bilaterale, alpha 0,01 di default. Non significativo = da leggere come zero (grigio).
- Meno di 52 settimane di storia: il titolo non va valutato (avviso).
- Portafoglio: ribilanciamento giornaliero, pesi rinormalizzati sui titoli con dati quel giorno.
- XEON non è un riferimento: volatilità ~0, correlazioni sempre ~0. Il rischio tassi lo misura IBGM (governativi 7-10).

- Performance a confronto: prezzi EUR corretti per i dividendi (yfinance `auto_adjust=True`) = al netto dei costi del fondo,
  prima di imposte. Serie sulle sole date comuni di titolo, portafoglio, ACWI, Euro Aggregate, XEON. XEON = liquidità
  per l'indice di Sharpe. Contributo al rischio: periodo comune, escluse le posizioni con meno di 104 settimane.

- File di Portfolio Performance: l'app non lo scrive mai. Claude lo modifica SOLO su richiesta esplicita di Paolo (es. correggere tassonomie),
  con questa procedura: PP chiuso (`pgrep -fl -i "portfolio performance"`); backup datato `portfolio2022.xml.bak-AAAAMMGG` nella stessa cartella;
  modifiche di testo mirate, mai reserializzare l'XML (XStream usa riferimenti relativi `security[N]` con un numero di `../` pari alla
  profondità: spostando un'assegnazione tra classificazioni di livello diverso va ricalcolato, copiando una voce già presente nella
  classificazione di arrivo); verifica con `load_pp` su vecchio e nuovo file (XML valido, titoli, prezzi, operazioni, movimenti e serie del
  valore identici, differenze solo nelle tassonomie volute) e `diff` limitato alle righe `<assignment>`; Paolo apre il file in PP per provarlo.
  Il 14/12/2026 corrette così 10 assegnazioni (6 rischi, 1 classe, 3 tipi): vedi AUDIT_TASSONOMIE.md.

## Prima cosa da fare in una nuova sessione
1. `pip install -r requirements.txt`, poi `pytest -q`.
2. `python -m corrtool IE00BJ5JNZ06` per provare con dati veri (la prima versione è stata scritta senza accesso
   a Yahoo: verificare che yfinance restituisca le serie attese, in particolare AWSRIE.SW, IBGM.MI, CBUF.DE).
3. Controllare che il percorso PP in `config.yaml` esista e che i BTP vengano letti.

## Valori attesi (calcolati l'11/12/2026, per controllo)
Storico completo, settimanali: ACWI SRI–Europe SRI 0,82; ACWI–Treasury −0,23; Euro Aggregate–Corp PAB 3-5Y 0,77;
WHCS (CBUF.DE)–ACWI 0,59; C3M–XEON 0,46. Finestra dal 26/04/2024: WHCS–ACWI 0,37; Euro Aggregate–Commodity −0,23.

## Idee aperte
- Correlazione mobile di ACWI con Euro Aggregate come indicatore di regime (azioni e obbligazioni insieme).
- Pesi del portafoglio letti direttamente dal file di Portfolio Performance invece che da config.yaml.
- Valutazione ESG per i titoli singoli e per i candidati nella scheda «Valuta un titolo» (ora solo per le posizioni).
