# Roadmap

Leggere solo i passaggi della fase in corso (indicata in `docs/status.md`).

Legenda: `[ ]` da fare, `[x]` fatto. Ogni fase termina con un risultato verificabile e si chiude solo quando entrambe le checklist ("Costruire" e "Capire e saper spiegare") sono complete.

Priorità: **[MVP]** va fatto per primo e basta per avere un progetto presentabile; **[Completo]** rende il progetto solido; **[Opzionale]** solo se resta tempo.

## Ordine di lavoro

Le fasi sono numerate nell'ordine in cui si affrontano: prima una versione sottile ma completa dall'inizio alla fine (fase 1), poi uno strumento nuovo per volta. Le fasi 7 e 8 si fanno solo se resta tempo.

Ogni fase si sviluppa in un proprio branch, con un commit per ogni passaggio, e si chiude con una pull request rivista da fabdendev (dettagli nel `CLAUDE.md`).

**Tempi.** Alla fine della fase 1 usare la sua durata per mettere una data alle fasi successive. Una scadenza serve, ma deve essere realistica.

**Tagliare senza sensi di colpa.** Un progetto piccolo e finito vale più di uno grande a metà.

## Fase 0 - Preparazione [MVP]
Risultato: repository ordinato con CI verde dal primo commit e decisioni iniziali scritte.

**Costruire**
- [x] 0.1 Creare il repository GitHub con README, licenza (per esempio MIT) e `.gitignore` per Python.
- [x] 0.2 Creare la struttura delle cartelle descritta nel `CLAUDE.md`.
- [x] 0.3 Preparare l'ambiente locale: Python 3.11 o superiore, ambiente gestito con uv, Docker.
- [x] 0.4 Configurare pre-commit con ruff (`ruff check` e `ruff format`).
- [x] 0.5 Creare il `Makefile` con i target minimi elencati nel `CLAUDE.md`.
- [x] 0.6 Prima GitHub Action che esegue lint e pytest (anche con un test vuoto).
- [x] 0.7 Decisioni iniziali, da annotare in `docs/decisions.md`:
  - [x] 0.7.1 Sottoinsieme di partenza: lingua, generi o periodo da considerare.
  - [x] 0.7.2 Libri di Gutenberg da usare per il RAG (prima selezione, circa 20).
  - [x] 0.7.3 LLM locale e modello di embeddings: spostata nella fase 1 (passaggio 1.7, vedi D3).
  - [x] 0.7.4 Nome del repository.
  - [x] 0.7.5 Strumenti della fase 1: ruff, uv, PostgreSQL con pgvector, con il confronto con le alternative.

**Capire e saper spiegare**
- [x] Cos'è un container e perché Docker rende il progetto riproducibile.
- [x] Cos'è la CI e cosa controlla la mia GitHub Action.
- [x] Perché uso branch, pull request e commit piccoli anche lavorando da solo.
- [x] Perché ho scelto Open Library e Gutenberg, e cosa rende interessante combinarli.
- [x] Nota `docs/learning/fase-0.md` scritta.

## Fase 1 - Gutenberg dall'inizio alla fine [MVP]
Risultato: catalogo e testi dei libri di D2 puliti e caricati in PostgreSQL con pgvector, una query SQL sul catalogo e un RAG minimo che risponde citando il libro.

In questa fase non ci sono Spark, Airflow, object storage né Open Library: gli script si lanciano a mano.

**Costruire**
- [x] 1.1 Documentare la fonte: regole d'uso di Project Gutenberg, mirror, colonne e frequenze di aggiornamento del catalogo (`docs/dataset.md`).
- [x] 1.2 Download del catalogo CSV da un mirror, salvato così com'è in `raw/gutenberg/<data dello snapshot>/` (D11, D12).
- [x] 1.3 Download dei testi dei libri di D2 da un mirror (ebook ID in D2 e D15).
- [ ] 1.4 Staging di Gutenberg con Python semplice:
  - [ ] 1.4.1 Pulire il catalogo (autori, lingue, soggetti).
  - [ ] 1.4.2 Separare il testo del libro da intestazione e piè di pagina di Project Gutenberg.
- [ ] 1.5 PostgreSQL con pgvector in Docker Compose, con i target `make up` e `make down`.
- [ ] 1.6 Caricare catalogo e testi in PostgreSQL e scrivere una query SQL sul catalogo con un risultato vero.
- [ ] 1.7 Scegliere l'LLM locale e il modello di embeddings (D3).
- [ ] 1.8 RAG minimo:
  - [ ] 1.8.1 Decidere cosa indicizzare: testi dei libri di Gutenberg, con autore, titolo e capitolo come metadati.
  - [ ] 1.8.2 Chunking: dividere i testi in frammenti, provando almeno due strategie (per esempio lunghezza fissa e per paragrafo o capitolo).
  - [ ] 1.8.3 Generare gli embeddings con sentence-transformers.
  - [ ] 1.8.4 Salvarli in PostgreSQL con pgvector, insieme ai metadati.
  - [ ] 1.8.5 Retrieval dei frammenti più simili alla domanda, con filtri sui metadati (autore, lingua, libro).
  - [ ] 1.8.6 Prompt per l'LLM locale che usa solo i frammenti recuperati e cita libro e capitolo.
- [ ] 1.9 Test con pytest su download, pulizia e caricamento.

**Capire e saper spiegare**
- [ ] Perché salvo i dati grezzi senza modificarli.
- [ ] Cos'è l'idempotenza e come la garantisco nell'ingestione.
- [ ] Rispondere a: "Cosa succede se il download si interrompe a metà?"
- [ ] Cos'è un embedding e cosa misura la similarità del coseno.
- [ ] Come funziona il RAG passo per passo, e perché si usa invece del fine-tuning.
- [ ] Pro e contro delle strategie di chunking che ho provato.
- [ ] Cosa sono le allucinazioni e come le riduco (grounding, citazioni, risposta "non lo so").
- [ ] Nota `docs/learning/fase-1.md` scritta.

## Fase 2 - Open Library, Spark e data lake [MVP]
Risultato: i dump di Open Library arrivano nel data lake, Spark li porta in tabelle pulite in Parquet e il livello curated è caricato in PostgreSQL.

**Costruire**
- [ ] 2.1 Documentare Open Library: schema dei dump, licenza, frequenza di aggiornamento, regole d'uso. Verificare i punti aperti di `docs/dataset.md`: formato TSV dei dump, presenza dell'ora in valutazioni e reading log, dimensione del dump delle edizioni.
- [ ] 2.2 Avviare l'object storage con API S3 (SeaweedFS o Garage, da decidere) con Docker Compose e creare il bucket del data lake.
- [ ] 2.3 Download dei dump di Open Library (autori e opere per primi, poi edizioni, valutazioni, reading log):
  - [ ] 2.3.1 Download in streaming dei file grandi, senza caricarli tutti in memoria.
  - [ ] 2.3.2 Retry, logging e verifica dell'integrità del file.
  - [ ] 2.3.3 Ripresa del download se si interrompe a metà.
- [ ] 2.4 Salvare tutto in `raw/` così com'è, partizionato per fonte e data dello snapshot (per esempio `raw/openlibrary/2026-11/`, `raw/gutenberg/2026-12-08/`), con un manifest per snapshot (SHA-256, `Last-Modified` della fonte: D12).
- [ ] 2.5 Gestire i casi di errore:
  - [ ] 2.5.1 Sorgente non disponibile.
  - [ ] 2.5.2 Snapshot già scaricato (rilanciare non deve duplicare i dati).
  - [ ] 2.5.3 File corrotto o incompleto.
  - [ ] 2.5.4 Schema cambiato.
- [ ] 2.6 Definire i tre livelli: `raw` (dati come arrivano), `staging` (puliti e tipizzati), `curated` (pronti per l'analisi).
- [ ] 2.7 Staging di Open Library con PySpark:
  - [ ] 2.7.0 Leggere i `.gz` (non divisibili: una sola partizione), ripartizionare esplicitamente e convertire subito in Parquet.
  - [ ] 2.7.1 Estrarre e appiattire il JSON dei dump (ultima colonna del TSV).
  - [ ] 2.7.2 Normalizzare le date di pubblicazione (spesso testo libero) in un anno.
  - [ ] 2.7.3 Normalizzare codici lingua e ISBN (10 e 13 cifre).
  - [ ] 2.7.4 Deduplicare autori ed edizioni.
  - [ ] 2.7.5 Applicare il filtro del sottoinsieme.
- [ ] 2.8 Livello curated, per esempio: autori, opere, edizioni, valutazioni aggregate, attività di lettura. Output in Parquet. Il collegamento con Gutenberg arriva nella fase 3.
- [ ] 2.9 Caricare il curated in PostgreSQL con tabelle indicizzate o partizionate.
- [ ] 2.10 Scrivere query analitiche di esempio (per esempio autori più letti, valutazioni per decennio di pubblicazione).
- [ ] 2.11 Annotare nel README le scelte fatte: partizioni, formato, modello dei dati.
- [ ] 2.12 Test con pytest sul download e sulle trasformazioni, con un piccolo campione di esempio.

**Capire e saper spiegare**
- [ ] Differenza tra object storage, file system e database, e perché il data lake usa l'object storage.
- [ ] Architettura di Spark: driver, executor, partizioni.
- [ ] Lazy evaluation: differenza tra trasformazioni e azioni.
- [ ] Cos'è uno shuffle e perché rallenta i job; cos'è un broadcast join.
- [ ] Perché un file gzip non è divisibile e cosa comporta per Spark.
- [ ] Perché uso Spark anche se su questi volumi non è indispensabile, e quali strumenti più semplici basterebbero.
- [ ] Perché Parquet e non CSV o JSON per i livelli staging e curated.
- [ ] Modello dei dati curated: tabelle, chiavi e relazioni (saperlo disegnare alla lavagna).
- [ ] Rispondere a: "Come gestisci date e dati sporchi inseriti dagli utenti?"
- [ ] Nota `docs/learning/fase-2.md` scritta.

## Fase 3 - Entity resolution, qualità e valutazione [MVP: 3.1-3.3 | Completo: 3.4-3.10]
Risultato: le due fonti sono collegate con precisione e recall misurate, la pipeline si ferma o segnala quando i dati non sono affidabili e il RAG ha una metrica di qualità.

**Costruire**
- [ ] 3.1 Entity resolution tra Gutenberg e Open Library:
  - [ ] 3.1.1 Normalizzare titoli e nomi degli autori (maiuscole, accenti, punteggiatura, ordine nome-cognome).
  - [ ] 3.1.2 Ridurre i confronti con un blocking (per esempio per iniziale dell'autore o lingua).
  - [ ] 3.1.3 Calcolare un punteggio di somiglianza e scegliere una soglia.
  - [ ] 3.1.4 Definire una regola per i libri che corrispondono a più opere (Open Library ha molti duplicati).
  - [ ] 3.1.5 Precisione: controllare a mano un campione di almeno 50 abbinamenti.
  - [ ] 3.1.6 Recall: misurare quanti libri di Gutenberg restano senza abbinamento e controllare a mano un campione dei non abbinati.
  - [ ] 3.1.7 Annotare precisione e recall in `docs/metrics.md`.
- [ ] 3.2 Tabella curated dei libri di Gutenberg collegati alle opere e query sulla quota di opere con testo disponibile su Gutenberg.
- [ ] 3.3 [Se si sceglie dbt] Spark porta i dump fino allo staging; dbt costruisce in SQL le tabelle curated dentro PostgreSQL, con i propri test sui dati.
- [ ] 3.4 Definire i controlli sui dati:
  - [ ] 3.4.1 Validità degli ISBN (cifra di controllo).
  - [ ] 3.4.2 Anni di pubblicazione plausibili (né nel futuro né assurdamente antichi).
  - [ ] 3.4.3 Codici lingua validi.
  - [ ] 3.4.4 Duplicati di autori ed edizioni.
  - [ ] 3.4.5 Valutazioni nell'intervallo consentito.
  - [ ] 3.4.6 Opere senza autore o edizioni senza opera.
  - [ ] 3.4.7 Variazione del numero di righe rispetto allo snapshot precedente.
  - [ ] 3.4.8 Freschezza: lo snapshot più recente è stato caricato?
- [ ] 3.5 Implementarli con pytest e i test di dbt, oppure con Great Expectations (decisione in questa fase).
- [ ] 3.6 Distinguere controlli bloccanti e controlli di avviso, e fermare la pipeline sui primi.
- [ ] 3.7 Salvare un report sintetico dei controlli in una tabella del warehouse.
- [ ] 3.8 Misurare la copertura dei test con pytest-cov e annotare il valore reale in `docs/metrics.md`.
- [ ] 3.9 Sicurezza e privacy:
  - [ ] 3.9.1 Verificare se reading log e valutazioni contengono identificativi di utenti; se sì, scartarli o renderli anonimi.
  - [ ] 3.9.2 Segreti solo in variabili d'ambiente.
  - [ ] 3.9.3 Permessi minimi su ogni servizio.
  - [ ] 3.9.4 Descrivere queste scelte nel README.
- [ ] 3.10 Valutazione del RAG:
  - [ ] 3.10.1 Preparare un set di domande con risposta attesa, metà sul catalogo e metà sui testi. Partire da 15-20 e ampliarlo: con così poche domande i risultati sono fragili.
  - [ ] 3.10.2 Metrica sul retrieval: per ogni domanda sui testi, il frammento giusto è tra i primi k recuperati? Calcolarla per ogni strategia di chunking.
  - [ ] 3.10.3 Metrica sulle risposte: scrivere il criterio di punteggio prima di calcolarlo, poi applicarlo.
  - [ ] 3.10.4 Annotare i risultati in `docs/metrics.md`.

**Capire e saper spiegare**
- [ ] Come funziona la mia entity resolution, cosa misurano precisione e recall, i miei valori e come li migliorerei.
- [ ] Dimensioni della qualità del dato: completezza, validità, unicità, coerenza, freschezza.
- [ ] Differenza tra test sul codice (unit test) e test sui dati.
- [ ] Dove mettere i controlli nella pipeline e perché.
- [ ] Rispondere a: "Come ti accorgi che lo snapshot di questo mese è sbagliato prima che arrivi agli utenti?"
- [ ] Rispondere a: "Come misuri se l'assistente risponde correttamente?", con i risultati delle strategie di chunking.
- [ ] Nota `docs/learning/fase-3.md` scritta.

## Fase 4 - Orchestrazione [MVP]
Risultato: pipeline che partono da sole, ognuna con la cadenza della sua fonte, e si possono rilanciare per qualsiasi periodo.

**Costruire**
- [ ] 4.1 Airflow in Docker Compose.
- [ ] 4.2 DAG mensile per Open Library: download, staging, entity resolution, curated, controlli.
- [ ] 4.3 DAG settimanale per Gutenberg: catalogo, nuovi testi, aggiornamento del collegamento con Open Library.
- [ ] 4.4 Retry, timeout, alert in caso di errore e schedulazione.
- [ ] 4.5 Parametrizzare i DAG per snapshot e fare il backfill di qualche periodo passato (solo Open Library: per Gutenberg il backfill non è possibile, D12).
- [ ] 4.6 Indicizzazione incrementale: un task Airflow aggiunge al vector database solo i libri nuovi.
- [ ] 4.7 Test nella CI che verifica che i DAG si importino senza errori.
- [ ] 4.8 Nel README, sezione "Come girerebbe su Cloud Composer" (stessi DAG, ambiente gestito), senza deployarlo.

**Capire e saper spiegare**
- [ ] Concetti di Airflow: DAG, task, operator, scheduler, executor.
- [ ] Perché i task devono essere idempotenti.
- [ ] Cos'è il backfill e cosa fa il parametro `catchup`.
- [ ] Come passano informazioni tra i task e perché non si passano dati grandi con XCom.
- [ ] Rispondere a: "Come rilanci la pipeline per lo snapshot di tre mesi fa?"
- [ ] Nota `docs/learning/fase-4.md` scritta.

## Fase 5 - API, container e CI/CD [Completo]
Risultato: un servizio che si avvia con un comando e si può mostrare dal vivo, con le immagini costruite dalla CI.

**Costruire**
- [ ] 5.1 API FastAPI con gli endpoint:
  - [ ] 5.1.1 `/health`.
  - [ ] 5.1.2 `/ask`: domanda in linguaggio naturale.
  - [ ] 5.1.3 Ricerca di autori e opere sul catalogo curated.
- [ ] 5.2 Validazione degli input con Pydantic, gestione degli errori e logging.
- [ ] 5.3 Dockerfile multi-stage e `docker-compose.yml` che avvia l'intero stack in locale.
- [ ] 5.4 Interfaccia minima (Streamlit o una pagina semplice) per la demo.
- [ ] 5.5 Test dell'API con pytest e TestClient.
- [ ] 5.6 GitHub Actions: lint, test, build delle immagini Docker.

**Capire e saper spiegare**
- [ ] Principi REST, metodi HTTP e codici di stato che uso.
- [ ] Cosa fa Pydantic e cosa succede con un input non valido.
- [ ] Come comunicano i container nella rete di Docker Compose.
- [ ] Differenza tra CI e CD.
- [ ] Rispondere a: "Come avvio tutto da zero su un'altra macchina?"
- [ ] Nota `docs/learning/fase-5.md` scritta.

## Fase 6 - Documentazione e colloquio [Completo]
Risultato: un repository che si capisce in due minuti e una storia che so raccontare con sicurezza.

**Costruire**
- [ ] 6.1 README con obiettivo, diagramma dell'architettura, avvio in pochi comandi, scelte, limiti e costi.
- [ ] 6.2 Diagramma dell'architettura (draw.io o Mermaid nel README).
- [ ] 6.3 GIF o breve video della demo.
- [ ] 6.4 Controllare la cronologia: commit piccoli con messaggi chiari, issue e pull request.
- [ ] 6.5 Aggiornare il CV (file LaTeX `PlushCV.tex`):
  - [ ] 6.5.1 Riattivare la riga GitHub nella sezione Contact (già pronta, commentata).
  - [ ] 6.5.2 Aggiungere un bullet sul progetto con numeri reali, presi da `docs/metrics.md`.
  - [ ] 6.5.3 Aggiungere alle skills solo gli strumenti usati davvero.

**Capire e saper spiegare**
- [ ] Racconto di 3 minuti: il problema, l'architettura, una scelta difficile, un errore e cosa ho imparato, cosa migliorerei.
- [ ] Approfondimento di 10 minuti, fase per fase, senza guardare il codice.
- [ ] Disegnare l'architettura alla lavagna a memoria.
- [ ] `docs/interview.md` con almeno 20 domande probabili e le mie risposte.
- [ ] Simulazione di colloquio con Claude Code, una in italiano e una in inglese, con valutazione delle risposte.
- [ ] Saper dire cosa farei con più tempo o in produzione (scalabilità, monitoraggio, costi, sicurezza).

## Fase 7 - Estensioni [Opzionale]
Risultato: uno o più pezzi in più, scelti tra streaming, text-to-SQL e infrastruttura come codice, solo se resta tempo.

**Costruire**
- [ ] 7.1 Streaming:
  - [ ] 7.1.1 Avviare Redpanda/Kafka in Docker Compose.
  - [ ] 7.1.2 Producer che riproduce reading log e valutazioni come eventi, in ordine temporale. Se i dati hanno solo la data, dichiarare nel README che il replay è una simulazione.
  - [ ] 7.1.3 Consumer che scrive gli eventi a piccoli blocchi in `raw/events/`.
  - [ ] 7.1.4 Documentare perché il consumer gira come servizio continuo e non come DAG.
- [ ] 7.2 Text-to-SQL sul catalogo curated:
  - [ ] 7.2.1 Connessione in sola lettura.
  - [ ] 7.2.2 Validazione della query prima dell'esecuzione.
  - [ ] 7.2.3 Scelta automatica tra RAG e text-to-SQL in base alla domanda.
- [ ] 7.3 Riscrivere il retrieval con LangChain o LlamaIndex dopo aver fatto la versione senza framework, per capire cosa fanno.
- [ ] 7.4 Terraform per le risorse GCP della fase 8 (bucket, dataset BigQuery, topic Pub/Sub, service account, ruoli):
  - [ ] 7.4.1 Scrivere i file in `infra/`.
  - [ ] 7.4.2 Validare con `terraform validate`, senza applicare. `terraform plan` con il provider Google può richiedere credenziali: nella CI solo `validate`.
  - [ ] 7.4.3 Eseguire il controllo nella CI.
- [ ] 7.5 Documentare nel README come si userebbe Terraform (`apply`) e come si spegnerebbe tutto (`destroy`).

**Capire e saper spiegare**
- [ ] Differenza tra batch e streaming, e quando ha senso ciascuno.
- [ ] Concetti di Kafka: topic, partizione, offset, consumer group; cosa significa "at least once".
- [ ] Rischi del text-to-SQL e come li ho mitigati.
- [ ] Vantaggi dell'infrastruttura come codice rispetto alla console.
- [ ] Ciclo di Terraform: `init`, `plan`, `apply`, `destroy`; cos'è lo state e perché va custodito.
- [ ] Rispondere a: "Perché usi Terraform se il progetto gira in locale?"
- [ ] Nota `docs/learning/fase-7.md` scritta.

## Fase 8 - Estensione GCP [Opzionale]
Risultato: almeno un pezzo del progetto gira davvero su GCP, nei limiti del free tier.
Da fare solo dopo la fase 6 e con la mia conferma esplicita prima di creare qualsiasi risorsa.

**Costruire**
- [ ] 8.1 Creare un progetto GCP dedicato e impostare un budget alert. L'alert avvisa soltanto: non blocca la spesa.
- [ ] 8.2 Creare un service account con permessi minimi.
- [ ] 8.3 Cloud Storage al posto dell'object storage locale, in una regione US (il free tier vale solo lì).
- [ ] 8.4 BigQuery al posto del warehouse locale, restando nei limiti gratuiti (1 TiB di query e 10 GiB di storage al mese). Nel sandbox senza carta non sono supportati streaming e DML e le tabelle scadono dopo 60 giorni: tenerne conto.
- [ ] 8.5 Facoltativo: Pub/Sub al posto del broker locale.
- [ ] 8.6 Facoltativo: deploy dell'API su Cloud Run.
- [ ] 8.7 Autenticazione da GitHub a GCP con Workload Identity Federation, senza chiavi.
- [ ] 8.8 Applicare Terraform e, a fine prova, eseguire `terraform destroy` per non lasciare risorse accese.
- [ ] 8.9 Aggiornare README e CV con ciò che gira davvero su GCP.

**Capire e saper spiegare**
- [ ] Differenze tra la versione locale e quella su GCP, e cosa ho dovuto cambiare nel codice.
- [ ] Come ho tenuto sotto controllo i costi.
- [ ] Principio del privilegio minimo applicato ai service account.
- [ ] Nota `docs/learning/fase-8.md` scritta.

## Vecchia numerazione

Fino al 2026-12-08 la roadmap aveva fasi tematiche e un ordine di lavoro a "fette". Le pull request fino alla #12 e alcune note citano i vecchi numeri.

| Prima | Ora |
| --- | --- |
| Fetta 1, tappa 1 (repository e CI) | Fase 0 |
| Fetta 1, tappe 2 e 3 | Fase 1 |
| Fetta 2 | Fase 2 |
| Fetta 3 | Fase 3 |
| Fetta 4 | Fasi 4, 5 e 6 |
| 0.7.3 | 1.7 |
| 1.1 (Open Library) | 2.1 |
| 1.1 (Gutenberg) | 1.1 |
| 1.2, 1.3 | 2.2, 2.3 |
| 1.4 (pezzi 1 e 2: downloader e catalogo) | 1.2 |
| 1.4 (pezzo 3: testi) | 1.3 |
| 1.5, 1.6 | 2.4, 2.5 |
| 1.7 | 7.1 |
| 1.8 | 1.9 e 2.12 |
| 2.1, 2.2 | 2.6, 2.7 |
| 2.3 | 1.4 |
| 2.4 | 3.1 |
| 2.5, 2.6, 2.7, 2.8 | 2.8, 2.9, 2.10, 2.11 (il collegamento con Gutenberg in 3.2) |
| 2.9 | 3.3 |
| 2.10 | 2.12 |
| Fase 3 (3.1-3.5, 3.7, 3.8) | Fase 4 (4.1-4.5, 4.7, 4.8) |
| 3.6 | 7.1.4 |
| Fase 4 (4.1-4.6) | 3.4-3.9 |
| 5.1-5.6 | 1.8 |
| 5.7 | 7.2 |
| 5.8 | 4.6 |
| 5.9 | 3.10 |
| 5.10 | 7.3 |
| Fase 6 (6.1-6.5) | Fase 5 (5.1-5.5) |
| 7.1 | 5.6 |
| 7.2, 7.3 | 7.4, 7.5 |
| Fase 8 | Fase 6 |
| Fase 9 | Fase 8 |
