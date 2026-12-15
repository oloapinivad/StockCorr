"""Spiegazione di ogni indicatore (cosa misura, come si legge, limiti) e letture dinamiche sui valori.

Testi in italiano, senza dipendenze dall'interfaccia: l'app li mostra nelle schede e nella pagina «Guida».
"""
from __future__ import annotations

from dataclasses import dataclass

from . import stats as S


@dataclass(frozen=True)
class Term:
    name: str
    short: str      # una riga, per i tooltip
    what: str       # cosa misura
    read: str       # come si legge
    caution: str    # limiti e trappole


TERMS: dict[str, Term] = {
    "corr": Term(
        "Correlazione (Pearson)",
        "Quanto due titoli si muovono nella stessa direzione, da −1 a +1.",
        "Misura se i rendimenti settimanali di due titoli salgono e scendono insieme. Dice la direzione comune, "
        "non l'ampiezza dei movimenti.",
        "Vicino a +1: si sovrappongono, aggiungere il titolo non diversifica. Vicino a 0: indipendenti, il caso "
        "migliore per diversificare. Negativo: si compensano (copertura). Sotto 0.3 è quasi sempre rumore.",
        "Sale nelle crisi: in quei periodi la diversificazione è peggiore di quanto dica la media. Le celle grigie "
        "non sono significative e vanno lette come zero.",
    ),
    "signif": Term(
        "Significatività (celle grigie)",
        "Se la correlazione può essere frutto del caso.",
        "Test t bilaterale. Con poche osservazioni anche una correlazione di 0.3 può essere casuale. Al livello 99% "
        "si accetta l'1% di probabilità che il legame sia fortuito.",
        "Cella colorata = significativa. Cella grigia in corsivo = non distinguibile da zero. Più osservazioni (n), "
        "più bassa la soglia: con n = 56 serve |r| > 0.34, con n = 372 basta 0.13.",
        "Significativo non vuol dire importante: con molti dati anche r = 0.15 è significativo ma conta poco.",
    ),
    "spearman": Term(
        "Correlazione di Spearman",
        "Come Pearson ma sull'ordine dei rendimenti: robusta agli eventi estremi.",
        "Invece dei valori usa il posto in classifica di ogni settimana (dalla peggiore alla migliore).",
        "Se Pearson è alta e Spearman molto più bassa, la sovrapposizione dipende da poche settimane estreme "
        "(di solito crisi). Se sono vicine, il legame è stabile.",
        "È un controllo. La soglia di ridondanza resta su Pearson, salvo che tu attivi «Richiedi conferma con Spearman».",
    ),
    "beta": Term(
        "Beta",
        "Di quanto si muove il titolo per un movimento dell'1% del riferimento.",
        "Pendenza della retta che lega i rendimenti settimanali del titolo a quelli del riferimento "
        "(covarianza / varianza del riferimento). A differenza della correlazione tiene conto della volatilità relativa.",
        "Beta 0.5: se il riferimento fa −10% il titolo fa in media −5%. Beta 1: si muove come il riferimento. "
        "Oltre 1: amplifica. Vicino a 0: indipendente. Negativo: copertura. Se l'intervallo di confidenza "
        "comprende lo zero, il beta non è distinguibile da zero.",
        "È una media sul passato, non una previsione. Con poche settimane l'intervallo è largo. Per un fondo "
        "obbligazionario il beta azionario dice poco: guarda la sensibilità ai tassi.",
    ),
    "beta_rates": Term(
        "Sensibilità ai tassi",
        "Beta verso i governativi euro 7-10 anni.",
        "Quanto il titolo si muove insieme ai prezzi dei governativi 7-10 anni. Quando i tassi salgono i prezzi "
        "scendono.",
        "Positivo: soffre quando i tassi salgono (duration lunga). Vicino a 0: poco sensibile. Negativo: guadagna "
        "quando i tassi salgono.",
        "Se il titolo è anche azionario, il beta semplice mescola i due effetti: usa il beta congiunto per separarli.",
    ),
    "r2": Term(
        "R² (varianza spiegata)",
        "Quota dei movimenti del titolo spiegata dal riferimento.",
        "È il quadrato della correlazione. R² 0.35 con ACWI: il 35% della variabilità settimanale del titolo segue "
        "l'azionario globale, il resto è specifico.",
        "Sopra 0.6 il titolo è in gran parte mercato e diversifica poco. Sotto 0.2 vive di fattori propri.",
        "R² alto con beta basso è possibile: il titolo segue il mercato ma con movimenti più piccoli.",
    ),
    "idio": Term(
        "Volatilità non spiegata (rischio proprio)",
        "Volatilità annua che resta una volta tolto il riferimento.",
        "Deviazione standard annualizzata dei residui della regressione: la parte di rischio che non dipende "
        "dal riferimento.",
        "Confrontala con la volatilità totale: se è quasi uguale, il titolo porta soprattutto rischio proprio "
        "(diversificante, ma non gratis). Se è molto più bassa, è soprattutto beta.",
        "Con prezzi sfasati (titoli poco liquidi) viene sottostimata.",
    ),
    "beta_asym": Term(
        "Beta nei ribassi e nei rialzi",
        "Il beta calcolato separatamente sulle settimane di calo e di rialzo del riferimento.",
        "Stessa regressione, ma solo sulle settimane in cui l'azionario di riferimento è sceso, o è salito.",
        "Beta ribassi maggiore di beta rialzi: partecipa più alle perdite che ai guadagni, protegge meno di quanto "
        "sembri. Il contrario: ha un cuscinetto nei cali. Simili: comportamento simmetrico.",
        "Ogni metà ha meno osservazioni e intervalli più larghi. Considera la differenza solo se gli intervalli "
        "non si sovrappongono.",
    ),
    "downside": Term(
        "Correlazione nei ribassi",
        "Correlazione con l'azionario solo nelle settimane in cui scende.",
        "Come la correlazione, ma calcolata soltanto sulle settimane negative del riferimento azionario.",
        "È quella che conta quando serve la diversificazione. Se è molto più alta della correlazione totale, "
        "il titolo si allinea al mercato proprio nei momenti difficili.",
        "Meno osservazioni della correlazione totale: controlla la significatività.",
    ),
    "beta_joint": Term(
        "Beta congiunto azioni + tassi",
        "Beta sull'azionario e sui tassi stimati insieme.",
        "Regressione su due fattori contemporaneamente. Azioni e tassi non sono indipendenti, quindi i beta "
        "semplici si sovrappongono.",
        "Confrontalo con i beta semplici: se il beta azionario scende molto, parte dell'effetto era in realtà "
        "tassi (tipico di corporate e high yield).",
        "Più parametri, intervalli più larghi. Se i due riferimenti sono molto correlati tra loro, i coefficienti "
        "sono instabili.",
    ),
    "beta_fx": Term(
        "Esposizione al dollaro",
        "Quanto il valore in euro segue il cambio euro-dollaro.",
        "Beta dei rendimenti settimanali in euro verso il valore del dollaro in euro (sale se il dollaro si rafforza). "
        "Un titolo in dollari non coperto ha beta vicino a 1, uno coperto o in euro vicino a 0.",
        "Beta +0,5 = se il dollaro perde il 10% contro l'euro, il titolo ha fatto in media −5% per effetto cambio. "
        "Per il portafoglio il valore è la quota di patrimonio che si comporta come se fosse in dollari. "
        "Un valore non significativo va letto come nessuna esposizione.",
        "È l'esposizione vista nei dati, non quella dichiarata: comprende anche il modo in cui il dollaro si è mosso "
        "con i mercati in quel periodo. Nelle azioni non coperte il beta è spesso ben sotto 1 (il dollaro tende a "
        "salire quando i mercati scendono) e l'intervallo è largo: non dimostra che siano coperte. Nei titoli di "
        "stato e nelle materie prime il cambio domina e il beta è vicino a 1.",
    ),
    "beta_port": Term(
        "Beta verso il portafoglio",
        "Quanto il titolo si muove rispetto al tuo portafoglio.",
        "Il beta con il portafoglio attuale come riferimento. È la misura più diretta di cosa fa il titolo al "
        "rischio complessivo.",
        "Per pesi piccoli, beta sotto 1: aggiungerlo riduce la volatilità del portafoglio. Sopra 1: la aumenta. "
        "Vicino a 1: non cambia nulla.",
        "È una stima al primo ordine. L'effetto esatto al 5% è nella tabella dedicata.",
    ),
    "add_effect": Term(
        "Effetto sulla volatilità (5%)",
        "Volatilità annua del portafoglio prima e dopo aver aggiunto il titolo al 5%.",
        "Simula il portafoglio con il titolo al 5%, riducendo gli altri in proporzione, su rendimenti settimanali.",
        "Differenza negativa: il titolo riduce il rischio. Positiva: lo aumenta. Un decimo di punto è trascurabile.",
        "Misura solo la volatilità: non guarda rendimento atteso, costi, tasse né il rischio di eventi estremi.",
    ),
    "perf": Term(
        "Performance a confronto",
        "Quanto sarebbe cresciuto 100 € investiti all'inizio del periodo.",
        "Serie ribasate a 100 sulla prima data comune. I prezzi sono in euro, con dividendi reinvestiti (prezzi "
        "corretti di Yahoo): al netto dei costi interni del fondo, ma prima di imposte e costi di negoziazione.",
        "Confronta la pendenza: il titolo contro il portafoglio mostra se ha aggiunto o tolto rendimento. ACWI è il "
        "mercato azionario, Euro Aggregate le obbligazioni, XEON la liquidità (il punto di partenza senza rischio).",
        "Dipende dal periodo scelto: un anno favorevole a un settore non dice nulla sul prossimo. Il confronto parte "
        "dalla prima data in cui tutte le serie hanno dati.",
    ),
    "cagr": Term(
        "Rendimento annualizzato",
        "Rendimento medio per anno, composto.",
        "Il rendimento cumulato del periodo riportato a un anno: (1 + totale)^(1/anni) − 1. Disponibile con circa "
        "un anno di dati.",
        "Serve per confrontare periodi di lunghezza diversa. Va sempre letto insieme alla volatilità.",
        "Su periodi brevi è molto instabile.",
    ),
    "maxdd": Term(
        "Calo massimo (max drawdown)",
        "La peggiore discesa dal massimo precedente nel periodo.",
        "Distanza percentuale tra un picco e il minimo successivo. «Oggi» è la distanza attuale dal massimo.",
        "Misura quanto si è sofferto nel momento peggiore. Confrontalo con quello del portafoglio: se il titolo cala "
        "molto di più, è più difficile da tenere nei periodi brutti.",
        "Dipende da un solo episodio e dal periodo scelto.",
    ),
    "sharpe": Term(
        "Rendimento per unità di rischio",
        "(Rendimento annualizzato − rendimento di XEON) / volatilità.",
        "Quanto rendimento oltre la liquidità si ottiene per ogni punto di volatilità. È l'indice di Sharpe, con XEON "
        "come tasso privo di rischio.",
        "Più alto è meglio. Confronta il titolo con il portafoglio: se è più alto, ha aggiunto rendimento a parità di "
        "rischio. Sotto 0 ha reso meno della liquidità.",
        "Instabile su periodi corti e ingannevole con rendimenti molto asimmetrici.",
    ),
    "capture": Term(
        "Cattura di rialzi e ribassi",
        "Quanta parte dei movimenti dell'azionario il titolo segue, in salita e in discesa.",
        "Rendimento medio del titolo diviso rendimento medio di ACWI, separatamente nelle settimane in cui ACWI sale "
        "e in cui scende.",
        "Cattura rialzi 0.7 e ribassi 0.4: segue il 70% dei rialzi ma solo il 40% dei cali, profilo desiderabile. "
        "Ribassi vicino a 1 o oltre: nessuna protezione.",
        "Ha senso soprattutto per titoli azionari; sulle settimane si usa la media, non è una previsione.",
    ),
    "poswk": Term(
        "Settimane positive",
        "Quota di settimane chiuse in guadagno.",
        "Frequenza dei rendimenti settimanali positivi nel periodo.",
        "Un titolo può avere molte settimane positive piccole e poche negative grandi: guardala insieme al calo massimo.",
        "Non dice nulla sull'ampiezza dei movimenti.",
    ),
    "quick": Term(
        "Colpo d'occhio",
        "Sei verdetti su cinque livelli e una sintesi: ha senso nel tuo portafoglio?",
        "Sintetizza diversificazione, sovrapposizione con i singoli titoli, effetto sul rischio, comportamento nei ribassi, "
        "rendimento per rischio e calo massimo. Ogni verdetto ha un livello da −2 (sfavorevole) a +2 (molto favorevole); la sintesi è la media.",
        "Verde: caratteristica favorevole, tanto più scuro quanto più netta. Grigio: neutro. Arancio e rosso: da guardare "
        "o sfavorevole. Sintesi: sopra +1.2 «Ha molto senso», sopra +0.4 «Ha senso», tra −0.4 e +0.4 «Dipende», "
        "sotto −0.4 «Poco sensato», sotto −1.2 «Non ha senso». Le soglie di ogni verdetto compaiono passando il mouse.",
        "La correlazione con il portafoglio nel suo insieme non è per forza un male; conta di più la sovrapposizione con un "
        "singolo titolo che hai già: se lo duplica compare un avviso e la sintesi non supera «Poco sensato». "
        "Le soglie sono convenzioni per orientarsi, non regole di decisione: contano anche costi, tasse, orizzonte e "
        "il motivo per cui vuoi il titolo. Un titolo azionario che «non ha senso» come diversificatore può averne come "
        "scelta di rendimento.",
    ),
    "vol": Term(
        "Volatilità annua",
        "Quanto oscilla il titolo in un anno.",
        "Deviazione standard dei rendimenti settimanali moltiplicata per √52.",
        "Ordini di grandezza: azionario globale 15%, governativi lunghi 6-8%, monetario meno dell'1%.",
        "È rischio di oscillazione, non di perdita permanente.",
    ),
    "rolling": Term(
        "Correlazione mobile",
        "La correlazione ricalcolata su una finestra che scorre.",
        "Mostra come cambia nel tempo il legame con azionario, tassi e portafoglio.",
        "Se la linea si muove molto, il valore medio è poco affidabile. La fascia grigia è la zona non significativa.",
        "Finestre corte danno molto rumore.",
    ),
    "risk": Term(
        "Contributo al rischio",
        "Quota della varianza del portafoglio dovuta a ciascuna posizione.",
        "peso × covarianza della posizione con il portafoglio ÷ varianza del portafoglio. Le quote sommano al 100%.",
        "Confrontala con il peso. Rapporto rischio/peso sopra 1.5: la posizione pesa nel rischio più di quanto "
        "pesi in capitale (concentra rischio). Sotto 0.5: diversifica.",
        "Dipende dal periodo e dalle altre posizioni. Una posizione volatile ma indipendente può pesare poco.",
    ),
    "redundancy": Term(
        "Ridondanza",
        "Due posizioni con correlazione alta coprono la stessa esposizione.",
        "Una coppia è ridondante se la correlazione supera la soglia (default 0.8) ed è significativa. Della coppia "
        "si segnala la posizione più piccola come candidata da rivedere.",
        "È un segnale per decidere dove guardare, non un ordine di vendita.",
        "Contano anche costi, tasse, orizzonte e scopo del titolo. Con poche settimane di storia la correlazione "
        "è incerta.",
    ),
    "twr": Term(
        "Rendimento ponderato nel tempo (TWR)",
        "Rendimento del portafoglio senza l'effetto di quando hai versato o prelevato.",
        "Concatena i rendimenti giornalieri del portafoglio (titoli + liquidità) togliendo i versamenti e i prelievi. "
        "Risponde a «come hanno lavorato gli investimenti», non a «quanto ho guadagnato in euro».",
        "L'indice parte da 100. Il valore annuo (CAGR) si confronta con i riferimenti. Utile in euro e rendimento possono "
        "divergere molto se i versamenti sono stati grandi e recenti.",
        "La liquidità conta con rendimento zero (gli interessi del conto non sono sempre registrati in Portfolio Performance), "
        "quindi un'alta liquidità abbassa il rendimento. Prezzi e transazioni sono quelli del file: se mancano, il dato è sbagliato.",
    ),
    "versato": Term(
        "Versato netto e utile",
        "Quanto hai messo dentro (versamenti meno prelievi) e quanto vale oggi.",
        "Versato = valore del portafoglio alla data di inizio dell'analisi (di default 01/01/2022; prima i dati di PP non sono considerati) "
        "+ depositi − prelievi da quel giorno: NON sono tutti i soldi messi da sempre, perché il valore iniziale contiene già i guadagni "
        "precedenti. Utile = valore attuale − versato: guadagno maturato dalla data di inizio (plusvalenze, cedole, dividendi, al netto delle imposte registrate).",
        "Se la linea del valore sta sopra quella del versato, il portafoglio ha guadagnato. La distanza è l'utile in euro.",
        "Si basa sui movimenti registrati in Portfolio Performance: se un versamento manca o ha la data sbagliata, versato e liquidità ne risentono.",
    ),
    "srri": Term(
        "Rischio 1-7 (SRI/SRRI)",
        "Indicatore sintetico di rischio dei fondi, da 1 (basso) a 7 (alto).",
        "È la classe di rischio della scheda KIID/KID di ogni fondo, che Portfolio Performance conserva nella tassonomia «Rischio». "
        "Il rischio medio del portafoglio è la media pesata sul valore delle posizioni investite (la liquidità è esclusa).",
        "Sotto 3: prudente. 3-4: moderato. Oltre 5: azionario aggressivo. Serve a vedere la direzione nel tempo, non il livello assoluto.",
        "È una classificazione ex ante basata sulla volatilità storica del fondo, non una previsione. Si applica alla classe attuale "
        "di ogni titolo anche nel passato.",
    ),
    "neff": Term(
        "Concentrazione e numero effettivo di posizioni",
        "Quanto il portafoglio dipende da poche posizioni.",
        "Peso della prima posizione e delle prime cinque, e numero effettivo di posizioni = 1 / somma dei quadrati dei pesi: "
        "è il numero di posizioni di uguale peso che darebbero la stessa concentrazione.",
        "Se il numero effettivo è molto più basso di quello reale, poche posizioni pesano troppo. Nessuna soglia giusta: dipende dallo scopo.",
        "Più ETF globali che si sovrappongono sembrano diversificazione ma contengono gli stessi titoli: guarda anche le correlazioni.",
    ),
    "scenario": Term(
        "Scenario di proiezione",
        "Quanto potrebbe valere il portafoglio se versi e rendi come ipotizzato.",
        "Aritmetica semplice: valore attuale, versamento mensile costante e rendimento annuo costante a tua scelta, con una fascia ±2 punti.",
        "Serve a capire quanto pesano i versamenti rispetto al rendimento. Con orizzonti brevi contano soprattutto i versamenti.",
        "Non è una previsione: i rendimenti reali non sono costanti e le tasse non sono considerate. Non è una raccomandazione.",
    ),
    "overlap_port": Term(
        "Sovrapposizione del portafoglio",
        "Quanto le tue posizioni si muovono insieme: correlazione media tra le coppie, pesata per quanto pesano.",
        "Media delle correlazioni settimanali (ultimi 3 anni) tra tutte le coppie di posizioni rischiose, ciascuna pesata per il prodotto dei pesi. "
        "La liquidità è esclusa.",
        "Più è bassa, più le posizioni si compensano. Sopra 0,5 molte posizioni fanno lo stesso mestiere; vicino a 0 o negativa il portafoglio è ben diversificato.",
        "Misura il passato: in una crisi le correlazioni tendono a salire. Due ETF diversi possono contenere gli stessi titoli: qui lo si vede dai rendimenti.",
    ),
    "ai_bubble": Term(
        "Sensibilità alla bolla AI",
        "Quanto perderebbe il portafoglio se il Nasdaq-100 (proxy dell'onda AI) calasse del 30%.",
        "Beta settimanale di ogni posizione verso il Nasdaq-100 (ultimi 3 anni), sommato con i pesi. La perdita è beta × (−30%).",
        "Un beta di 0,2 significa −6% sul portafoglio se il Nasdaq-100 cala del 30%. Il tetto che imposti limita questa sensibilità.",
        "È uno stress ipotetico, lineare e basato sul passato: non è una previsione e non cattura l'effetto contagio (vendite forzate, correlazioni che salgono).",
    ),
    "scenari": Term(
        "Scenari macro",
        "Cosa farebbe il portafoglio in cinque mondi ipotetici: bolla AI, recessione, stagflazione, disinflazione, crescita.",
        "Ogni scenario è un insieme di shock su cinque riferimenti (azioni mondiali, Nasdaq-100, governativi euro, oro, materie prime). "
        "L'effetto su ogni posizione si stima con i beta storici verso questi riferimenti e si somma con i pesi.",
        "Guarda lo scenario peggiore e se gli interventi lo peggiorano: un portafoglio più «efficiente» in condizioni normali può reggere peggio un mondo specifico.",
        "Shock scelti da me come ordini di grandezza, non previsioni. Relazioni lineari e stabili nel tempo (non lo sono: in crisi le correlazioni cambiano).",
    ),
    "monitor_picco": Term(
        "Calo dal massimo (monitor)",
        "Di quanto è sceso l'indice azionario di riferimento rispetto al suo massimo storico.",
        "Prezzo di oggi diviso il massimo raggiunto fin lì, meno 1. L'«episodio» di calo comincia quando l'indice esce dalla fascia vicina al massimo "
        "(parametro `rearm`) e finisce quando ci rientra.",
        "Zero = al massimo. Un calo del 10% è normale ogni pochi anni, uno del 20% è un mercato orso. Il percentile dice quanto è raro il calo di oggi nella storia disponibile.",
        "Non dice se il calo continuerà né quando finirà: i massimi si superano solo dopo. La storia dell'indice è breve (circa nove anni): pochi episodi.",
    ),
    "gradini": Term(
        "Gradini di acquisto",
        "Regole fissate a freddo: a certi cali dal massimo si investe una quota prestabilita della liquidità spendibile.",
        "Ogni gradino sblocca una quota cumulata della liquidità spendibile (liquidità + monetario − riserva). L'importo da investire ora è quota cumulata × "
        "(spendibile + già investito nell'episodio) − già investito, letto dalle operazioni di Portfolio Performance.",
        "Serve a decidere prima, senza emozioni: né tutto subito né tutto fermo. La riserva non si tocca mai. «Simula in Interventi» passa l'importo al calcolo, che propone cosa comprare.",
        "Nei mercati che salgono, aspettare di solito rende meno che investire subito (vedi la prova storica). Il pregio è la disciplina, non un rendimento in più. Non è consulenza finanziaria.",
    ),
    "interventi": Term(
        "Possibili interventi",
        "Pesi che minimizzano una funzione costo (rischio, sovrapposizione, perdita media nei cinque scenari) dentro i vincoli scelti.",
        "Ottimizzazione sui dati storici: costo = (1−w)·[rischio e sovrapposizione] + w·[media pesata del quadrato della perdita nei cinque scenari macro] "
        "+ penalità per allontanarsi dal portafoglio attuale. Niente doppioni: due posizioni con correlazione ≥ soglia di ridondanza (come in «Candidati da rivedere») sono penalizzate, così ne resta una sola. Vincoli: quota azionaria, esposizione all'onda AI, liquidità, tetto per posizione, rotazione, ESG. "
        "Con i cursori fermi sul portafoglio attuale il risultato cambia il meno possibile. Niente rendimenti attesi.",
        "Il selettore di aggressività sposta azioni contro obbligazioni; quello AI misura quanto il portafoglio soffrirebbe di un crollo del Nasdaq-100. "
        "Il risultato è uno spunto matematico da discutere, non un ordine.",
        "Non è consulenza finanziaria. Usa correlazioni passate (instabili) e shock ipotetici, ignora costi, tasse e liquidità degli strumenti, e tende a "
        "concentrarsi sui titoli che nel passato recente sono andati meglio per rischio: tieni la rotazione bassa.",
    ),

}


BETA_PRIMER = [
    "Il beta risponde a una domanda semplice: **quando il riferimento si muove dell'1%, di quanto si muove il titolo?**",
    "Si ottiene mettendo su un grafico, settimana per settimana, il rendimento del riferimento (asse orizzontale) e "
    "quello del titolo (asse verticale). Il beta è la **pendenza della retta** che passa meglio tra i punti.",
    "Non è la correlazione: la correlazione dice quanto i punti stanno vicini alla retta (affidabilità del legame), "
    "il beta dice quanto la retta è ripida (ampiezza del legame). Un titolo può seguire il mercato in modo "
    "ordinato ma con movimenti piccoli: correlazione alta, beta basso.",
    "Qui ci sono tre beta, con tre riferimenti diversi: **azionario** (ACWI), **tassi** (governativi 7-10 anni) e "
    "**portafoglio** (il tuo). Ognuno risponde a una domanda: quanto dipende dalle azioni, dai tassi, e che effetto "
    "ha sul tuo rischio complessivo.",
]

BETA_SCALE = [
    ("sotto 0", "Si muove al contrario del riferimento: copertura."),
    ("0 – 0.3", "Quasi indipendente: il riferimento spiega poco."),
    ("0.3 – 0.8", "Segue il riferimento in modo attenuato: reagisce meno del mercato."),
    ("0.8 – 1.2", "Si muove come il riferimento."),
    ("sopra 1.2", "Amplifica: reagisce più del riferimento (in salita e in discesa)."),
    ("intervallo con lo 0", "Se l'intervallo di confidenza comprende lo zero, il beta non si distingue da zero."),
]


# ---------------------------------------------------------------- letture dinamiche

def _s(x: float, d: int = 2) -> str:
    return f"{x:+.{d}f}"


def read_beta(b: S.Beta | None, ref: str, alpha: float = 0.01) -> str:
    if b is None:
        return "Dati insufficienti."
    conf = f"{1 - alpha:.0%}"
    if not b.significant:
        return (f"Beta {_s(b.beta)} verso {ref}, ma l'intervallo al {conf} [{_s(b.lo)}, {_s(b.hi)}] comprende lo zero: "
                "non è distinguibile da zero, leggilo come nessuna sensibilità.")
    a = abs(b.beta)
    forza = ("molto attenuato" if a < 0.3 else "attenuato" if a < 0.8 else
             "quasi uguale" if a < 1.2 else "amplificato")
    verso = "nella stessa direzione" if b.beta > 0 else "in direzione opposta"
    return (f"Se {ref} fa −10%, il titolo ha fatto in media {-10 * b.beta:+.1f}% ({forza}, {verso}). "
            f"Intervallo al {conf} del beta: [{_s(b.lo)}, {_s(b.hi)}] su {b.n} settimane.")


def read_r2(b: S.Beta | None, ref: str, vol: float) -> str:
    if b is None:
        return "Dati insufficienti."
    return (f"{b.r2:.0%} dei movimenti settimanali segue {ref}; il resto ({1 - b.r2:.0%}) è specifico del titolo. "
            f"Volatilità propria {b.resid_vol:.1%} su una volatilità totale di {vol:.1%}.")


def read_asym(down: S.Beta | None, up: S.Beta | None) -> str:
    if down is None or up is None:
        return "Osservazioni insufficienti per separare ribassi e rialzi."
    diff = down.beta - up.beta
    overlap = down.lo <= up.hi and up.lo <= down.hi
    if overlap:
        return (f"Beta nei ribassi {_s(down.beta)}, nei rialzi {_s(up.beta)}: gli intervalli si sovrappongono, "
                "non c'è asimmetria dimostrabile.")
    if diff > 0:
        return (f"Beta nei ribassi {_s(down.beta)} contro {_s(up.beta)} nei rialzi: partecipa più alle perdite che ai "
                "guadagni, protegge meno di quanto suggerisca il beta complessivo.")
    return (f"Beta nei ribassi {_s(down.beta)} contro {_s(up.beta)} nei rialzi: ha un cuscinetto nei cali del mercato.")


def read_joint(eq: S.Beta | None, rt: S.Beta | None, simple_eq: S.Beta | None, simple_rt: S.Beta | None) -> str:
    if eq is None or rt is None:
        return "Dati insufficienti."
    parts = [f"Beta azionario {_s(eq.beta)} e beta tassi {_s(rt.beta)} stimati insieme (R² {eq.r2:.0%})."]
    if simple_eq is not None and abs(simple_eq.beta - eq.beta) > 0.1:
        parts.append(f"Il beta azionario semplice era {_s(simple_eq.beta)}: la differenza è effetto tassi.")
    if simple_rt is not None and abs(simple_rt.beta - rt.beta) > 0.1:
        parts.append(f"Il beta tassi semplice era {_s(simple_rt.beta)}: la differenza è effetto azionario.")
    if not eq.significant:
        parts.append("Il beta azionario congiunto non è significativo.")
    if not rt.significant:
        parts.append("Il beta tassi congiunto non è significativo.")
    return " ".join(parts)


def read_beta_port(b: S.Beta | None) -> str:
    if b is None:
        return "Dati insufficienti."
    if not b.significant:
        return f"Beta verso il portafoglio {_s(b.beta)}: non distinguibile da zero, cioè quasi indipendente."
    if b.beta < 0.9:
        return (f"Beta verso il portafoglio {_s(b.beta)}: sotto 1, in piccola quantità riduce la volatilità "
                "complessiva.")
    if b.beta > 1.1:
        return (f"Beta verso il portafoglio {_s(b.beta)}: sopra 1, in piccola quantità aumenta la volatilità "
                "complessiva.")
    return f"Beta verso il portafoglio {_s(b.beta)}: vicino a 1, non cambia sensibilmente il rischio."


def read_fx(b: S.Beta | None, alpha: float = 0.01) -> str:
    """Lettura del beta verso il dollaro di un titolo."""
    if b is None:
        return "Cambio euro-dollaro: dati insufficienti."
    if not b.significant:
        return (f"Beta {_s(b.beta)} verso il dollaro, intervallo [{_s(b.lo)}, {_s(b.hi)}] che comprende lo zero: "
                "nessuna esposizione al cambio dimostrabile (coerente con un titolo coperto o in euro).")
    forza = "quasi del tutto" if b.beta > 0.8 else "in parte" if b.beta > 0.3 else "poco"
    if b.beta < 0:
        return (f"Beta {_s(b.beta)} verso il dollaro: guadagna quando il dollaro si indebolisce. "
                f"Se il dollaro perde il 10% contro l'euro, il titolo ha fatto in media {-10 * b.beta:+.1f}%.")
    return (f"Segue {forza} il cambio: se il dollaro perde il 10% contro l'euro, il titolo ha fatto in media "
            f"{-10 * b.beta:+.1f}% per questo effetto (beta {_s(b.beta)}, intervallo [{_s(b.lo)}, {_s(b.hi)}]).")


def read_fx_port(b: S.Beta | None) -> str:
    """Lettura del beta verso il dollaro dell'intero portafoglio."""
    if b is None:
        return "Cambio euro-dollaro: dati insufficienti."
    if not b.significant:
        return (f"Portafoglio: beta {_s(b.beta)} verso il dollaro, non distinguibile da zero. "
                "Nei dati il cambio non lo muove in modo dimostrabile.")
    if b.beta < 0:
        return (f"Portafoglio: beta {_s(b.beta)} verso il dollaro. Se il dollaro perde il 10% contro l'euro, il "
                f"portafoglio ha fatto in media {-10 * b.beta:+.1f}%. Non è una posizione corta sul dollaro: è l'effetto "
                "dei titoli europei e dei mercati, che nel periodo sono saliti quando il dollaro scendeva.")
    return (f"Portafoglio: beta {_s(b.beta)} verso il dollaro, cioè circa il {100 * b.beta:.0f}% del patrimonio si è "
            f"comportato come se fosse in dollari. Se il dollaro perde il 10% contro l'euro, il portafoglio "
            f"perde in media {10 * b.beta:.1f}% per effetto cambio.")


def read_risk(name: str, weight: float, share: float) -> str:
    ratio = share / weight if weight else 0.0
    if share < -0.05:
        return (f"{name} pesa il {weight:.1f}% in capitale e contribuisce per {share:.1f}% al rischio: "
                "lo riduce (si muove in controtendenza rispetto al resto).")
    if abs(share) < 0.5:
        return f"{name} pesa il {weight:.1f}% in capitale e ha un contributo al rischio trascurabile ({share:.1f}%)."
    if ratio > 1.5:
        return f"{name} pesa il {weight:.1f}% in capitale ma il {share:.1f}% nel rischio: concentra rischio."
    if ratio < 0.5:
        return f"{name} pesa il {weight:.1f}% in capitale e solo il {share:.1f}% nel rischio: diversifica."
    return f"{name}: {weight:.1f}% del capitale, {share:.1f}% del rischio."
