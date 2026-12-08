# Current status

Update this file at the end of every session.

- **Current phase:** 1 - Gutenberg end to end, on the `phase-1` branch (PR at the end of the phase). On 2026-12-08 the roadmap was reordered: phases only, in the working order of the old slices (table "Old numbering" at the end of `docs/roadmap.md`). On the same day the whole repository was translated into English.
- **Phase 0:** closed. Decisions D1-D6 in `docs/decisions.md`; the choice of LLM and embeddings (formerly 0.7.3) is step 1.7.
- **Phase 1, done:**
  - 1.1 Gutenberg rules and catalogue documented in `docs/dataset.md` (*Robot Access Policy* and *Offline Catalogs* read on 2026-12-08).
  - 1.2 Generic downloader (`ingestion/download.py`, PR #6 and #8, D7-D10) and catalogue (`ingestion/gutenberg.py`, `make gutenberg-catalog`, PR #10, D11-D14). Catalogue downloaded on 2026-12-08 into `raw/gutenberg/2026-12-08/` (numbers in `docs/metrics.md`); unchanged since 8 November despite the weekly schedule. All 21 titles of D2 found (IDs in the D2 update, edition with the lowest ID: D15; PR #12).
  - 1.3 Texts of the 21 books from the main collection of the mirror (D17), with the name rule `-0`, `-8`, no suffix: `ingestion/gutenberg_texts.py`, list in `ingestion/rag_books.csv`, `make gutenberg-texts`. Downloaded on 2026-12-08 into `raw/gutenberg/2026-12-08/texts/` (12.1 MB; numbers in `docs/metrics.md`). Found that the `-8` files are Windows-1252, not Latin-1.
  - 1.4.1 Catalogue staging with pandas (D18) into Parquet (D19), bridge tables for authors, languages, subjects and bookshelves (D20): `transform/gutenberg_catalog.py`, `make gutenberg-staging`. Run on 2026-12-08: 79,769 books, 36,958 authors, 4.3 s (numbers in `docs/metrics.md`). Author key = name and years without role; `locc` stays a raw string (multi-valued, not split).
  - 1.4.2 Text staging (D21): `transform/gutenberg_texts.py`, also run by `make gutenberg-staging`. 21 of 21 texts into `texts.parquet`, decoded by name suffix (`-8` as Windows-1252), BOM and CRLF removed, text kept between the START and END markers (exactly one each, or the run stops). Two generations of files: 16 with only the markers, 5 with header and licence. Left in the text on purpose: "Produced by" credits (3 books) and an "End of Project Gutenberg's ..." line (4 books), to handle in chunking or quality checks.
- **Next step:** 1.5, read only its steps in `docs/roadmap.md` (Docker Engine must be installed in Ubuntu first).
- **To review at the end of the phase:** the downloader's `.lock` files stay in `raw/`, also for names tried and not found (`8954-0.txt.lock`); text staging reads only `*.txt` (tested). Code review of step 1.4 in a new session (rule 7).
- **Phase 0 quiz:** complete. On 2026-11-17 the Docker item was ticked, on 2026-11-27 the other three (CI, branches and PRs, sources). All the "Understand and explain" items of phase 0 are ticked. To practise: the first answers were keywords and became complete only with follow-up questions. An interview needs the whole answer, with a concrete example:
  - Branches and PRs: also mention the PR description as documentation; example of reverting PR #8 (squash merge: `git revert <commit>`; with a merge commit `-m 1` is needed).
  - Sources: say what each one brings (Open Library: catalogue and dirty data; Gutenberg: texts for the RAG) and define precision and recall on the concrete case: precision = correct share of the matched pairs, recall = share found among the Gutenberg books that really have a work in Open Library.
- **Open notes:**
  - Development environment (2026-11-27): only the desktop PC, the laptop is gone. Done: Ubuntu in WSL2, repository in `~/developer/literary-data-platform`, uv, GNU Make 4.4.1, git; the GPU (RTX 4060 Ti, 16 GB of VRAM) is visible from WSL2. To do:
    - install Docker Engine inside Ubuntu (needed from step 1.5);
    - install Ollama inside Ubuntu (needed from step 1.7);
    - create `.wslconfig` in `C:\Users\<user>\` with the budget of `CLAUDE.md` (20 GB, 12 processors): WSL2 now sees 15 GB, the default.
  - GitHub: add the reviewer as a collaborator (Write role). Done on 2026-11-17: ruleset `protect-main` on `main` (PR required with 0 approvals, `lint-and-test` check required and branch up to date, no force push or deletion, empty bypass list), secret scanning and push protection on. To do: allow only merge commits in the ruleset (D16).
  - Claude Code: `ask` permissions in `.claude/settings.json` for `terraform apply`/`destroy`, `docker compose down -v`, `docker volume rm`, `docker system prune`, `git push --force`, `gcloud`; a `/quiz-fase` skill for the end-of-phase quiz; consider the "Learning" output style.
  - Answer the reviewer's questions: hours per week, target roles and job ads, start date of the applications, level with Python, SQL and Docker.
