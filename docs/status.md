# Stato attuale

Aggiornare questo file alla fine di ogni sessione.

- **Fase in corso:** 1 - Gutenberg dall'inizio alla fine, sul branch `phase-1` (PR a fine fase). Il 2026-12-08 la roadmap è stata riordinata: solo fasi, nell'ordine di lavoro delle vecchie fette (tabella "Vecchia numerazione" in fondo a `docs/roadmap.md`).
- **Fase 0:** chiusa. Decisioni D1-D6 in `docs/decisions.md`; la scelta di LLM ed embeddings (ex 0.7.3) è il passaggio 1.7.
- **Fase 1, fatto:**
  - 1.1 Regole e catalogo di Gutenberg documentati in `docs/dataset.md` (lette *Robot Access Policy* e *Offline Catalogs* il 2026-12-08).
  - 1.2 Downloader generico (`ingestion/download.py`, PR #6 e #8, D7-D10) e catalogo (`ingestion/gutenberg.py`, `make gutenberg-catalog`, PR #10, D11-D14). Catalogo scaricato il 2026-12-08 in `raw/gutenberg/2026-12-08/` (numeri in `docs/metrics.md`); fermo all'8 novembre nonostante l'aggiornamento settimanale. Trovati tutti i 21 titoli di D2 (ID nell'aggiornamento di D2, edizione con l'ID più basso: D15; PR #12).
  - 1.3 Testi dei 21 libri dalla collezione principale del mirror (D17), con la regola dei nomi `-0`, `-8`, senza suffisso: `ingestion/gutenberg_texts.py`, lista in `ingestion/rag_books.csv`, `make gutenberg-texts`. Scaricati il 2026-12-08 in `raw/gutenberg/2026-12-08/texts/` (12,1 MB; numeri in `docs/metrics.md`). Scoperto che i file `-8` sono Windows-1252, non Latin-1.
- **Prossimo passo:** 1.4, staging di Gutenberg con Python semplice: pulire il catalogo (1.4.1) e separare il testo da intestazione e piè di pagina (1.4.2), decodificando i `-8` come Windows-1252 e togliendo BOM e CRLF.
- **Da rivedere a fine fase:** in `raw/` restano i file `.lock` del downloader, anche per i nomi provati e non trovati (`8954-0.txt.lock`): lo staging deve leggere solo i `*.txt`.
- **Quiz fase 0:** completo. Il 2026-11-17 spuntata la voce su Docker, il 2026-11-27 le altre tre (CI, branch e PR, fonti). Tutte le voci "Capire e saper spiegare" della fase 0 sono spuntate. Da allenare: le prime risposte erano parole chiave e sono diventate complete solo con le domande di approfondimento. A colloquio serve la risposta intera, con un esempio concreto:
  - Branch e PR: citare anche la descrizione della PR come documentazione; esempio del revert della PR #8 (squash merge: `git revert <commit>`; con un merge commit serve `-m 1`).
  - Fonti: dire cosa porta ciascuna (Open Library catalogo e dati sporchi, Gutenberg testi per il RAG) e definire precisione e recall sul caso concreto: precisione = quota corretta tra le coppie abbinate, recall = quota trovata tra i libri di Gutenberg che hanno davvero un'opera su Open Library.
- **Note aperte:**
  - Ambiente di sviluppo (2026-11-27): solo il PC fisso, il portatile non c'è più. Fatto: Ubuntu in WSL2, repository in `~/developer/literary-data-platform`, uv, GNU Make 4.4.1, git; la GPU (RTX 4060 Ti, 16 GB di VRAM) è visibile da WSL2. Da fare:
    - installare Docker Engine dentro Ubuntu (serve dal passaggio 1.5);
    - installare Ollama dentro Ubuntu (serve dal passaggio 1.7);
    - creare `.wslconfig` in `C:\Users\<utente>\` con il budget del `CLAUDE.md` (20 GB, 12 processori): ora WSL2 vede 15 GB, il valore predefinito.
  - GitHub: aggiungere il revisore come collaborator (ruolo Write). Fatto il 2026-11-17: ruleset `protect-main` su `main` (PR obbligatoria con 0 approvazioni, check `lint-and-test` richiesto e branch aggiornato, niente force push né cancellazione, bypass vuoto), secret scanning e push protection attivi.
  - Claude Code: permessi `ask` in `.claude/settings.json` per `terraform apply`/`destroy`, `docker compose down -v`, `docker volume rm`, `docker system prune`, `git push --force`, `gcloud`; skill `/quiz-fase` per il quiz di fine fase; valutare l'output style "Learning".
  - Rispondere alle domande del revisore: ore a settimana, ruoli e annunci di riferimento, data di inizio candidature, livello con Python, SQL e Docker.
