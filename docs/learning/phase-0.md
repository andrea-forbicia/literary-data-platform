# Phase 0 - Preparation

Revision notes for the interview. For each topic: the concept, how it is done in the project, the alternatives and the edge cases. At the end, the likely questions.

Result of the phase: a tidy repository, green CI from the first commit, initial decisions written in `docs/decisions.md`.

---

## 1. Containers and Docker

### The concept

- **Image:** a read-only package with everything needed to run a program: system files, libraries, runtime (for example Python 3.12), code and configuration. It is built from a `Dockerfile`, in layers. Each instruction creates a layer, and unchanged layers stay cached.
- **Container:** a running instance of an image, that is an isolated process (with its own filesystem, network and processes) that still uses the kernel of the host system. The image is the "class", the container is the "object".
- **Volume:** disk space managed by Docker that outlives the container. The container is disposable; the data that must stay (for example the PostgreSQL database) lives in volumes.
- **Docker Compose:** a YAML file that describes several services together (PostgreSQL, Airflow, the API), with networks, volumes and environment variables. `docker compose up` starts everything, `docker compose down` stops it.

### Container versus virtual machine

| | Container | Virtual machine |
| --- | --- | --- |
| Kernel | shared with the host | its own |
| Start-up | seconds | minutes |
| Size | tens or hundreds of MB | GB |
| Isolation | good, but weaker | stronger |

On Windows, Linux containers cannot use the Windows kernel: in the project Docker Engine is installed inside Ubuntu in WSL2, a light virtual machine with a Linux kernel, and the containers run there. This is why `.wslconfig` limits the RAM and processors of WSL2, and therefore of Docker too.

### Why it makes the project reproducible

The classic problem is "it works on my PC": different versions of Python, of PostgreSQL or of system libraries, or a different operating system. With Docker:
- the version of every service is written in the file (for example an exact tag of the PostgreSQL image), so whoever clones the repository gets the same version;
- there is no need to install PostgreSQL or Airflow on the machine: Docker is enough;
- the environment is the same locally, in CI and in the cloud.

### In the project

In phase 0 Docker is only installed (step 0.3); the first `docker-compose.yml`, with PostgreSQL and pgvector, comes in phase 1 (step 1.5). Rules already set in `CLAUDE.md`:
- light images with a pinned version (never `latest`, which changes over time and breaks reproducibility);
- no secrets in images: passwords and keys only from environment variables and `.env`, which git ignores;
- data and volumes in the WSL2 filesystem, never under `/mnt/c`, which is much slower.

### Edge cases

- **`docker compose down` versus `docker compose down -v`:** the first stops and removes the containers, but the volumes stay, so the data is still there at the next `up`. The second also deletes the volumes, that is the data. This is why `-v`, `docker volume rm` and `docker system prune` need explicit confirmation.
- **Running `docker compose up` twice:** if the containers are already running and the configuration has not changed, nothing happens; if it has changed, Compose recreates only the modified services.
- **Container versus image with the same name:** changing a file inside a running container does not change the image; when the container is recreated, the change is lost.

---

## 2. CI and the project's GitHub Action

### The concept

**CI (Continuous Integration):** for every proposed change, a clean server checks out the code and runs automatic checks (lint, tests). If a check fails, the change does not enter `main`. It finds problems early, while they are small and it is clear which commit caused them, and it does not depend on the developer's memory ("did I run the tests?").

CD (Continuous Delivery/Deployment) is the next step: automatically releasing what passed the CI. For now the project has only CI.

### What `.github/workflows/ci.yml` does

| Part | What it does | Why |
| --- | --- | --- |
| `on: push` to `main` and `pull_request` | runs on every pull request and every push to `main` | the PR is checked before the merge, `main` after |
| `permissions: contents: read` | the workflow token can only read the repository | least privilege: a compromised third-party action could not write |
| `concurrency` with `cancel-in-progress` | a new push to the same branch cancels the previous run still in progress | no time wasted on code already superseded |
| `timeout-minutes: 10` | stops a stuck run | without a timeout, a hanging test would use minutes up to GitHub's limit |
| `actions/checkout`, `astral-sh/setup-uv` with a pinned version | checks out the code and installs an exact version of uv | reproducibility: an update of the actions does not change the CI suddenly |
| `enable-cache: true` | keeps the package cache between runs | faster installs |
| `uv sync --locked` | installs Python 3.12 (from `.python-version`) and the exact versions of `uv.lock` | if `uv.lock` is out of sync with `pyproject.toml`, it **fails** instead of silently updating it |
| `make lint` | `ruff check .` and `ruff format --check .` | the same commands I use locally: no difference between CI and PC |
| `make test` | the whole pytest suite | |

### The levels of checks

1. **pre-commit** (locally, before every commit): ruff with `--fix`, ruff format, blocks files above 1 MB, detects private keys, leftover conflict markers, valid YAML and TOML, end of file and trailing whitespace.
2. **CI** (on the server, on every PR): lint and tests on a clean machine.

Why both: pre-commit gives immediate feedback, but it can be skipped (`git commit --no-verify`) or not installed on another PC. The CI cannot be skipped, especially when `main` is protected and requires a green CI to merge.

### Edge cases

- **pre-commit fixes a file:** the commit fails and the files have been changed; just run `git add` and commit again.
- **I added a dependency with `pip install` instead of `uv add`:** it works locally, but `uv.lock` does not contain it and the CI fails on import. This is exactly the kind of error the CI must catch.
- **A test passes locally and fails in CI:** it usually depends on something that exists only on my PC (an uncommitted file, an environment variable, a Windows path). The clean CI machine makes it visible.
- **The "empty" test:** `tests/test_package.py` checks that every subpackage (`ingestion`, `transform`, `quality`, `ai`, `api`) imports. It is small, but it checks that the package is installed correctly and that the CI pipeline works end to end. It is parametrised (`pytest.mark.parametrize`): one case per subpackage, so if one fails it is clear which.

---

## 3. Branches, pull requests and small commits when working alone

### The flow

1. `main` contains only working code.
2. Each phase gets a branch (`phase-1`), opened from `main` (D16). Until PR #12, each piece of work had its own branch (`chore/project-structure`, `docs/initial-decisions`).
3. Small commits in the format `type: description` (`feat`, `fix`, `docs`, `test`, `chore`, `refactor`), one per step.
4. At the end of the phase a pull request is opened: the CI checks it, the reviewer reads the diff, then it is merged with a merge commit.

### Why even alone

- **`main` always works:** a half-done experiment stays on its branch.
- **The CI has a place to act:** the PR is the moment when the checks stop broken code before it enters `main`.
- **Reading the diff:** the PR shows the whole change, and that is where mistakes are found.
- **Documentation:** the PR description explains what, why and which alternatives. In six months (or in an interview) it is the history of the project.
- **It is how teams work:** in an interview I can say I already use it.

### Why small commits

- **Easy revert:** if a commit breaks something, `git revert` removes only that one.
- **`git bisect`:** finds the commit that introduced a bug with a binary search; it works well only if every commit is small and leaves the code working.
- **Simpler review:** a commit with a single idea is understood in a minute.
- **Useful messages:** the prefix tells the type of change right away, and the history reads as a list of changes.

### Edge cases

- **Merge commit versus squash:** the project's PRs were merged with a merge commit (`Merge pull request #1 ...`), which keeps the small commits of the branch; only PR #8 was squashed. Squash merges them into a single commit: cleaner history, but the detail is lost and a single step can no longer be reverted. With one PR per phase, merge commits are the rule (D16).
- **Branch behind `main`:** it is updated with a merge or a rebase of `main` before the PR is merged; the CI runs again on the updated code.
- **`git push --force`:** rewrites history on the server; on a shared branch it makes others lose work. In the project it needs explicit confirmation.

---

## 4. The sources: Open Library and Project Gutenberg

### What they offer

| | Open Library | Project Gutenberg |
| --- | --- | --- |
| What | bibliographic catalogue: authors, works, editions, ratings, reading log | public domain ebooks: catalogue and full texts |
| Strength | rich metadata and a huge number of titles | full text of the books |
| Format | monthly gzip dumps, TSV with a JSON record in the last column | CSV catalogue, RDF metadata, `.txt` files from mirrors |
| Licence | no explicit licence: the Internet Archive asserts no new rights over the data | public domain texts, with the Gutenberg terms of use |

### Why these two

- **Open and legal data:** no personal, customer or employer data; I can show everything.
- **Respectful access:** dumps and mirrors designed for bulk downloads, so no scraping and no massive API calls.
- **Real volume:** tens of millions of records in Open Library justify Spark, Parquet and a warehouse, without being unmanageable on a PC.
- **Realistically dirty data:** dates in different formats, duplicates, missing fields: there is real cleaning and quality-check work.

### What makes combining them interesting

The two sources complement each other: Open Library knows *what a book is about* (author, editions, subjects, ratings), Gutenberg has *the text*. Linking them makes it possible, for example, to answer a question about the catalogue and then quote a passage of the text.

The link, however, is not given: there is no reliable common key. It has to be built with **entity resolution** (phase 3): matching title and author approximately, handling variants ("Twain, Mark" versus "Mark Twain"), subtitles and the many duplicates of Open Library. It is measured with two numbers:
- **precision:** the share of the matches found that are correct;
- **recall:** the share of the Gutenberg books that have a work in Open Library and were actually matched.

It is the hardest part and the most interesting one to talk about in an interview, because it is a real data engineering problem: integrating sources that were not designed to go together.

### Subset (decisions D1 and D2)

Start small: English fiction, about 1800-1930, and about 20 Gutenberg books chosen to test the RAG (groups by author and little-known titles). The volume grows only when the pipeline works.

---

## 5. The other tools of phase 0

Details and alternatives in `docs/decisions.md` (D5 and D6). In short:

- **uv:** manages the Python version, `.venv`, dependencies and the `uv.lock` lockfile. `uv run` runs a command in the project environment without activating it, and first syncs it with the lockfile.
- **ruff:** lint (`ruff check`) and format (`ruff format`) in a single tool. Active rules: pycodestyle (E, W), pyflakes (F), import order (I), bugbear (B), pyupgrade (UP), simplifications (SIM).
- **Makefile:** short commands, the same for everyone (`make setup`, `make lint`, `make format`, `make test`). The CI uses the same targets, so local and CI cannot diverge. `make setup` can be run again safely: `uv sync` changes nothing if the environment is already in sync.
- **`src/` layout:** the tests import the installed package, not the current folder, so a packaging error makes the tests fail instead of staying hidden.
- **`.gitattributes` with `eol=lf`:** LF line endings on every system. On Windows git could convert to CRLF, and a shell script with CRLF fails inside a Linux container.

---

## Likely questions

1. **What is the difference between an image and a container? And between a container and a virtual machine?**
2. **Why does Docker make a project reproducible? What does it not solve?** (It does not solve, for example, hardware differences such as the GPU, or data kept outside the repository.)
3. **What happens to the PostgreSQL data with `docker compose down`? And with `down -v`?**
4. **What does your CI check, and what happens if `uv.lock` is out of sync?**
5. **Why do you have both pre-commit and CI?**
6. **You work alone: why do you use branches and pull requests?**
7. **What is the difference between a merge commit and a squash merge, and which one do you use?**
8. **Why Open Library and Gutenberg, and what is hard about linking them?**
9. **How do you measure the quality of the link between the two sources?**
10. **Why uv and not pip or Poetry? Why ruff?**

## Official documentation

- Docker, *Get started* (image, container, volume): https://docs.docker.com/get-started/
- GitHub Actions, *Understanding GitHub Actions*: https://docs.github.com/en/actions/about-github-actions/understanding-github-actions
- uv, *Projects*: https://docs.astral.sh/uv/concepts/projects/
- pre-commit: https://pre-commit.com/
