# insights_engine

![CI](https://github.com/VittoLym/insights_engine/actions/workflows/ci.yml/badge.svg)

Scans a GitHub repository, finds the code that shows real engineering decisions (transactions, retries, auth guards, messaging, caching) and turns it into **drafts** for LinkedIn and X: a post, a thread and a code screenshot. It works with repositories in several languages. Nothing is published until I review and approve it.

> **Status:** personal project, work in progress. Generation, review and Bluesky publishing are in use. X can be used through its API or through a browser mode that presses Post only after you confirm (experimental). LinkedIn is wired in (text posts with the kit's image). The dev.to module exists but is not wired into `publish.py` yet.

## How it works

1. **Scan** a repository and rank its files by relevance (`scanner/`). Test files (by name, folder or language convention), `node_modules` and symlinks are skipped.
2. **Detect the language** of each file and the concepts it shows (concurrency, resilience, event-driven, security, performance), using signals that are specific to that language.
3. **Pick the best snippet**: the whole function with the most engineering signals, one kit per file and per series.
4. **Generate** a LinkedIn post and an X thread with an LLM. The prompt only allows claims that are visible in the code or in my own note.
5. **Audit** the draft and flag what to double-check: invented numbers, tools that are not in the snippet, intentions I never stated.
6. **Render** the code screenshot with Playwright (Ray.so).
7. **Review** every kit in the terminal: approve, discard or edit.
8. **Publish** only approved kits. Each platform is recorded per kit, so a re-run never posts twice.

```
content_factory/
└── Kit_1_<series>_<date>/
    ├── kit.json              # status, post, thread, warnings, where it was published
    ├── linkedin.md
    ├── x_thread.md
    └── 1_authority_shot.png
```

## Supported languages

| Language | Snippets | Language-specific signals |
|---|---|---|
| TypeScript, JavaScript | whole function or method | base signals |
| Python | whole function, with decorators and multi-line signatures | `asyncio`, `tenacity`, `transaction.atomic`, `celery`... |
| Go | functions and methods with receivers | `sync.Mutex`, `errgroup`, `context.WithTimeout`... |
| Java, Kotlin | whole method | `@Transactional`, `@Retryable`, `@KafkaListener`, coroutines... |
| C#, Rust | whole method | `Task.WhenAll`, `Polly`, `tokio::spawn`... |

Other code files (for example Ruby or PHP) are still scanned, but their snippet is extracted by the LLM instead of by the parser.

## Design choices

- **Human in the loop.** The tool drafts, I decide. Publishing is a separate command that defaults to a dry run.
- **Grounded generation.** No numbers, tools or plans that are not in the snippet or in my note. Anything suspicious is flagged before I approve.
- **Model fallback chain.** If a model is overloaded or fails, the next one in `LLM_CHAIN` takes over. Overloaded models are skipped for a few minutes (cooldown).
- **Validated output.** The X thread is requested as JSON and every tweet is length-checked.
- **Idempotent publishing.** Per-platform state lives in `kit.json`. An approved or published kit is never overwritten by a new run.

## Project layout

```
main.py             generate kits from a repository
review.py           terminal review: approve / discard / edit
publish.py          publish approved kits (dry run unless --confirm)
kits.py             kit state on disk (kit.json)
status.py           show every kit's state and where it was published
audit.py            flags unsupported claims in a draft
gemini_adp.py       prompts and post / thread generation
scanner/            repository scan, scoring, languages, snippet selection
llm/                model chain with fallback and cooldown
render/             code screenshot
publishers/         Bluesky, X (API and browser), dev.to, LinkedIn clients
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

The `x-browser` platform uses your Brave if it is installed (Chromium is the fallback).

## Usage

```bash
# 1. Generate kits. The note is optional: one or two sentences in your own words.
python main.py --repo https://github.com/<user>/<project> --note "The hardest problem in this repo and what I decided"

# 2. Review them in the terminal
python review.py

# 3. Publish the approved ones
python publish.py --platforms bluesky            # dry run, sends nothing
python publish.py --platforms bluesky --confirm  # publishes for real

# At any point: see what state each kit is in and where it was published
python status.py
```

A kit goes `pending` (generated) -> `approved` (reviewed) -> `published`, and publication is tracked per platform, so a kit already posted to Bluesky can still go to X.

Useful options: `main.py --top-n 12 --kits 4`, `publish.py --platforms bluesky,x-browser,linkedin --limit 1 --gap 60`.

### Platforms

| Platform | How | Notes |
|---|---|---|
| `bluesky` | API | Use an App Password. |
| `x` | API | The X API is pay-per-use, so posting costs credits. |
| `x-browser` | Browser, with your confirmation | Experimental. No API cost. See below. |
| `linkedin` | API | Text post with the kit's first PNG as the image. The access token expires and must be renewed. |

**`x-browser`.** The first run opens a Brave window (or the browser in `BROWSER_PATH`): log in to X yourself, once. The session is kept in `.browser_profile/`, which is git-ignored and should be treated like a password. The tool types the thread into the composer and stops so you can review it. When you answer `s` in the terminal it presses **Post** (or **Post all** for a thread) for you; answer `p` if you posted it yourself, anything else to skip. Nothing is published without that answer. It never stores your credentials. Driving X's web interface with a script may go against its rules, which is why every post needs your explicit confirmation. The browser stays open afterwards and is reused on the next run; set `X_BROWSER_CLOSE=1` to close it automatically. X changes its interface from time to time, so this mode can break.

## Configuration

Copy `.env.example` to `.env`.

| Variable | Needed for |
|---|---|
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Content generation (at least one provider in `LLM_CHAIN`) |
| `LLM_CHAIN` | Ordered list of models, e.g. `gemini:gemini-3.8-flash,gemini:gemini-3.1-flash-lite,groq:openai/gpt-oss-120b` |
| `BS_HANDLE`, `BS_PASSWORD` | Bluesky (use an App Password, not your real password) |
| `X_API_KEY`, `X_API_SECRET`, `X_ACCESS_TOKEN`, `X_ACCESS_TOKEN_SECRET` | X through the API (`x`) |
| `BROWSER_PATH` | Optional. Full path to the browser used by `x-browser` (Brave is found on its usual paths) |
| `X_BROWSER_CLOSE` | Optional. Set to `1` to close the browser when `x-browser` finishes (default: leave it open) |
| `DEVTO_API_KEY` | dev.to (not wired into `publish.py` yet) |
| `ACCESS_TOKEN`, `URN_PERSON` | LinkedIn (`linkedin`). The token expires: when the tool says so, generate a new one |

Model names change over time. Check what your key can use in the provider's console and update `LLM_CHAIN`.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests use no network, API keys or browser: models, publishers and the browser are replaced by fakes. GitHub Actions runs `ruff`, `pytest` and `gitleaks` on every push.

## Privacy

Code snippets are sent to the LLM providers you configure and to Ray.so to render the screenshot. Do not run the tool on private or confidential code unless you are comfortable with that. Free tiers of some providers may use prompts to improve their products, so check their terms first. Use it on code you have the right to share, and do not publish another person's code as your own.

## Known limitations

- The "seniority" score counts keyword mentions in a few files. It is a heuristic for ranking, not an assessment of anyone.
- Concept detection is keyword based. Language-specific signals exist for eight languages and are less tuned than the TypeScript ones.
- The prompts speak in the first person, so the tool is meant for my own repositories.
- A thread that fails halfway on a platform is not resumed. Check the account before retrying.

## Roadmap

- [x] Repository as a CLI argument
- [x] Review step before publishing
- [x] Unit tests and CI
- [x] Multi-language scanning and snippet extraction
- [x] Publish to X without the paid API (browser mode, confirmed post by post)
- [ ] Per-project notes stored in a file
- [ ] A mode for other people's public repositories (third person, credit to the author)
- [ ] Remove secrets from code before sending it to the LLM
- [x] Wire LinkedIn into `publish.py`
- [ ] Wire dev.to into `publish.py`
- [ ] Architecture diagrams generated from the real code
- [ ] Scheduled publishing

## How I used AI in this project

I define what the tool should do and decide what gets published. AI assistants helped write and review much of the code, including the refactor into modules, the tests and the prompts. I run the tool, read every draft and check it against the code before I approve it.

## Author

**Alexander Assón**, Backend / Full Stack Engineer, Mendoza, Argentina.
[LinkedIn](https://linkedin.com/in/devvitto) · [GitHub](https://github.com/VittoLym)