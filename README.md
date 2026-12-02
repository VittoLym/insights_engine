# insights_engine

![CI](https://github.com/VittoLym/insights_engine/actions/workflows/ci.yml/badge.svg)

Scans my own GitHub projects, finds the code that shows real engineering decisions (transactions, auth guards, messaging, retries, caching) and turns it into **drafts** for LinkedIn and X: a post, a thread and a code screenshot. Nothing is published until I review and approve it.

> **Status:** personal project, work in progress. Generation, review and the Bluesky and X publishers are implemented. The dev.to and LinkedIn modules exist but are not wired into `publish.py` yet.

## How it works

1. **Scan** a repository and rank its files by relevance (`scanner/`). Test files, `node_modules` and symlinks are skipped.
2. **Detect concepts** (concurrency, resilience, event-driven, security, performance) and pick the best snippet, one kit per file and per series.
3. **Generate** a LinkedIn post and an X thread with an LLM. The prompt only allows claims that are visible in the code or in my own note.
4. **Audit** the draft and flag what to double-check: invented numbers, tools that are not in the snippet, intentions I never stated.
5. **Render** the code screenshot with Playwright (Ray.so).
6. **Review** every kit in the terminal: approve, discard or edit.
7. **Publish** only approved kits. Each platform is recorded per kit, so a re-run never posts twice.

```
content_factory/
└── Kit_1_<series>_<date>/
    ├── kit.json              # status, post, thread, warnings, where it was published
    ├── linkedin.md
    ├── x_thread.md
    └── 1_authority_shot.png
```

## Design choices

- **Human in the loop.** The tool drafts, I decide. Publishing is a separate command that defaults to a dry run.
- **Grounded generation.** No numbers, tools or plans that are not in the snippet or in my note. Anything suspicious is flagged by the audit step before I approve.
- **Model fallback chain.** If a model is overloaded or fails, the next one in `LLM_CHAIN` takes over. Overloaded models are skipped for a few minutes (cooldown).
- **Validated output.** The X thread is requested as JSON and every tweet is length-checked, so a model cannot return a truncated or badly formatted thread.
- **Idempotent publishing.** Per-platform state lives in `kit.json`. A kit that is approved or published is never overwritten by a new run.

## Project layout

```
main.py             generate kits from a repository
review.py           terminal review: approve / discard / edit
publish.py          publish approved kits (dry run unless --confirm)
kits.py             kit state on disk (kit.json)
audit.py            flags unsupported claims in a draft
gemini_adp.py       prompts and post / thread generation
scanner/            repository scan, scoring, seniority heuristics
llm/                model chain with fallback and cooldown
render/             code screenshot
publishers/         X, Bluesky, dev.to, LinkedIn clients
tests/              pytest suite
```

## Getting started

Requires Python 3.10 or newer.

```bash
git clone https://github.com/VittoLym/insights_engine.git
cd insights_engine
python -m venv .venv
.venv\Scripts\activate          # Windows (use: source .venv/bin/activate on Linux/macOS)
pip install -r requirements.txt
playwright install chromium
cp .env.example .env            # then fill in your keys
```

## Usage

```bash
# 1. Generate kits. The note is optional: one or two sentences in your own words.
python main.py --repo https://github.com/<user>/<project> --note "The hardest problem in this repo and what I decided"

# 2. Review them in the terminal
python review.py

# 3. Publish the approved ones
python publish.py --platforms bluesky            # dry run, sends nothing
python publish.py --platforms bluesky --confirm  # publishes for real
```

Useful options: `main.py --top-n 12 --kits 4`, `publish.py --platforms bluesky,x --limit 1 --gap 60`.

## Configuration

Copy `.env.example` to `.env`.

| Variable | Needed for |
|---|---|
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Content generation (at least one provider in `LLM_CHAIN`) |
| `LLM_CHAIN` | Ordered list of models, e.g. `gemini:gemini-3.8-flash,gemini:gemini-3.1-flash-lite,groq:openai/gpt-oss-120b` |
| `BS_HANDLE`, `BS_PASSWORD` | Bluesky (use an App Password, not your real password) |
| `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_TOKEN_SECRET` | X |
| `DEVTO_API_KEY` | dev.to (not wired into `publish.py` yet) |
| `ACCESS_TOKEN`, `URN_PERSON` | LinkedIn (not wired into `publish.py` yet) |

Model names change over time. Check what your key can use in the provider's console and update `LLM_CHAIN`.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests use no network, API keys or browser: models and publishers are replaced by fakes. GitHub Actions runs `ruff`, `pytest` and `gitleaks` on every push.

## Privacy

Code snippets are sent to the LLM providers you configure and to Ray.so to render the screenshot. Do not run the tool on private or confidential code unless you are comfortable with that. Free tiers of some providers may use prompts to improve their products, so check their terms first.

## Known limitations

- The "seniority" score counts keyword mentions in a few files. It is a heuristic for ranking, not an assessment of anyone.
- Concept detection is keyword based and tuned for TypeScript / NestJS projects.
- A thread that fails halfway on a platform is not resumed. Check the account before retrying.

## Roadmap

- [x] Repository as a CLI argument
- [x] Review step before publishing
- [x] Unit tests and CI
- [ ] Per-project notes stored in a file
- [ ] Remove secrets from code before sending it to the LLM
- [ ] Wire LinkedIn and dev.to into `publish.py`
- [ ] Architecture diagrams generated from the real code
- [ ] Support for Python and Go repositories
- [ ] Scheduled publishing

## How I used AI in this project

I define what the tool should do and decide what gets published. AI assistants helped write and review much of the code, including the refactor into modules, the tests and the prompts. I run the tool, read every draft and check it against the code before I approve it.

## Author

**Alexander Assón**, Backend / Full Stack Engineer, Mendoza, Argentina.
[LinkedIn](https://linkedin.com/in/devvitto) · [GitHub](https://github.com/VittoLym)