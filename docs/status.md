# Stato attuale

Aggiornare questo file alla fine di ogni sessione.

- **Fetta in corso:** 1, tappa 1 - Repository e CI
- **Ultimo passaggio completato:** 0.7, tranne 0.7.3 (decisioni D1-D6 in `docs/decisions.md`: narrativa inglese 1800-1930, 20 libri per il RAG, nome del repository, ruff, uv, PostgreSQL con pgvector, layout `src/`, Python 3.12).
- **Passo in corso:** 1.4, diviso in tre pezzi:
  1. Downloader generico (`ingestion/download.py`: streaming, `.part` atomico, idempotenza, retry con backoff e `Retry-After` limitato, SHA-256): fatto (PR #6). Review del 2026-11-27 in una sessione nuova: corretta la corsa tra due download dello stesso file (lock con `flock`, D10), aggiunti `fsync` prima della rinomina e test mancanti. Correzione nel merge su `main` con la PR #8. Decisioni D7-D10.
  2. Catalogo di Gutenberg: codice e test fatti (`ingestion/gutenberg.py`, `make gutenberg-catalog`), solo CSV (D11), percorso con la data del download (D12), dal mirror PGLAF. PR #10 rivista da fabdendev il 2026-11-28: corretti la data dello snapshot (solo oggi, UTC, D12), il caricamento di `.env` con python-dotenv (D13), `DATA_DIR` assoluto (D14) e il testo di D12 sullo SHA-256; aggiunto il test della data predefinita. Approvata da fabdendev il 2026-11-29 e nel merge su `main`. Il 2026-11-30 `docs/dataset.md` tradotto in inglese (PR #11, nel merge). Il 2026-12-08 il sito di Gutenberg è tornato: lette *Robot Access Policy* e *Offline Catalogs* (sintesi in `docs/dataset.md`), PGLAF verificato nell'elenco ufficiale dei mirror, catalogo scaricato con `make gutenberg-catalog` in `raw/gutenberg/2026-12-08/` (numeri in `docs/metrics.md`, nuovo). Il catalogo è fermo all'8 novembre nonostante l'aggiornamento settimanale. Trovati tutti i 21 titoli di D2 (ID nell'aggiornamento di D2); per i titoli con più edizioni l'ID più basso (D15).
  3. Testi dei 21 libri di D2 da un mirror, con gli ebook ID di D2: da fare. Prima leggere il *Mirroring How-To* (`/help/mirroring.html`) per il percorso dei testi sul mirror.
- **Prossimo passo:** pezzo 3: leggere il *Mirroring How-To*, poi scaricare i testi dei 21 libri dal mirror PGLAF. Annotare nel manifest (passi 1.5-1.6) anche il `Last-Modified` della fonte.
- **Quiz fase 0:** completo. Il 2026-11-17 spuntata la voce su Docker, il 2026-11-27 le altre tre (CI, branch e PR, fonti). Tutte le voci "Capire e saper spiegare" della fase 0 sono spuntate; la fase 0 si chiude con la 0.7.3 nella tappa 3. Da allenare: le prime risposte erano parole chiave e sono diventate complete solo con le domande di approfondimento. A colloquio serve la risposta intera, con un esempio concreto:
  - Branch e PR: citare anche la descrizione della PR come documentazione; esempio del revert della PR #8 (squash merge: `git revert <commit>`; con un merge commit serve `-m 1`).
  - Fonti: dire cosa porta ciascuna (Open Library catalogo e dati sporchi, Gutenberg testi per il RAG) e definire precisione e recall sul caso concreto: precisione = quota corretta tra le coppie abbinate, recall = quota trovata tra i libri di Gutenberg che hanno davvero un'opera su Open Library.
- **Note aperte:**
  - 0.7.3 (LLM ed embeddings) rimandata alla tappa 3 della fetta 1: la casella generale 0.7 resta aperta fino ad allora.
  - Ambiente di sviluppo (2026-11-27): solo il PC fisso, il portatile non c'è più. Fatto: Ubuntu in WSL2, repository in `~/developer/literary-data-platform`, uv, GNU Make 4.4.1, git; la GPU (RTX 4060 Ti, 16 GB di VRAM) è visibile da WSL2. Da fare:
    - installare Docker Engine dentro Ubuntu (serve dalla tappa 2 della fetta 1);
    - installare Ollama dentro Ubuntu (serve dalla tappa 3);
    - creare `.wslconfig` in `C:\Users\<utente>\` con il budget del `CLAUDE.md` (20 GB, 12 processori): ora WSL2 vede 15 GB, il valore predefinito.
  - GitHub: aggiungere il revisore come collaborator (ruolo Write). Fatto il 2026-11-17: ruleset `protect-main` su `main` (PR obbligatoria con 0 approvazioni, check `lint-and-test` richiesto e branch aggiornato, niente force push né cancellazione, bypass vuoto), secret scanning e push protection attivi.
  - Claude Code: permessi `ask` in `.claude/settings.json` per `terraform apply`/`destroy`, `docker compose down -v`, `docker volume rm`, `docker system prune`, `git push --force`, `gcloud`; skill `/quiz-fase` per il quiz di fine fetta; valutare l'output style "Learning".
  - Rispondere alle domande del revisore: ore a settimana, ruoli e annunci di riferimento, data di inizio candidature, livello con Python, SQL e Docker.
