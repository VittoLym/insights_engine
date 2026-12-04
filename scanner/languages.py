"""Soporte multilenguaje: detectar el lenguaje, reconocer tests y extraer funciones.

Todo lo que depende del lenguaje vive acá, para que el resto del código no sepa
si el repo es TypeScript, Python, Go o Java.
"""
import os
import re
from dataclasses import dataclass

TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "e2e", "testing",
             "fixtures", "__mocks__", "mocks", "testdata"}
TEST_TOKENS = {"spec", "test", "tests", "mock", "mocks", "e2e", "seed", "fixture", "fixtures"}


@dataclass(frozen=True)
class Language:
    name: str
    fence: str                 # etiqueta para markdown y para Ray.so
    extensions: tuple
    block_style: str           # "braces" | "indent"
    function_re: re.Pattern    # línea donde empieza una función o método
    test_file_re: re.Pattern   # nombres de archivo de test propios del lenguaje
    comment: str               # prefijo de comentario de línea


# Palabras que parecen llamadas pero son estructuras de control.
_CTRL = r"(?!(?:if|for|while|switch|catch|return|else|do|try|with|elif|foreach|using|lock)\b)"
_JS_FUNCTION = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\b"
    r"|^\s*(?:export\s+)?(?:const|let)\s+\w+\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*(?::\s*[^=]+)?=>"
    r"|^\s*(?:(?:public|private|protected|static|async|readonly|override|abstract)\s+)*" + _CTRL +
    r"[A-Za-z_$][\w$]*\s*(?:<[^>]*>)?\s*\([^)]*\)\s*(?::\s*[^{;=]+)?\{\s*$"
)
_JAVA_LIKE = re.compile(
    r"^\s*(?:(?:public|private|protected|internal|static|final|synchronized|abstract|default|"
    r"native|async|override|virtual|sealed)\s+)+(?:<[^>]+>\s+)?[\w<>\[\],.?\s]+?\s+\w+\s*\("
)


def _lang(name, fence, exts, style, fn, tests, comment="//"):
    return Language(name, fence, tuple(exts), style, re.compile(fn) if isinstance(fn, str) else fn,
                    re.compile(tests), comment)


LANGUAGES = [
    _lang("typescript", "typescript", [".ts", ".tsx"], "braces", _JS_FUNCTION,
          r"\.(spec|test|e2e-spec)\.(ts|tsx)$|\.d\.ts$"),
    _lang("javascript", "javascript", [".js", ".jsx", ".mjs"], "braces", _JS_FUNCTION,
          r"\.(spec|test|e2e-spec)\.(js|jsx|mjs)$"),
    _lang("python", "python", [".py"], "indent", r"^\s*(?:async\s+)?def\s+\w+\s*\(",
          r"^test_.*\.py$|_test\.py$|^conftest\.py$", "#"),
    _lang("go", "go", [".go"], "braces", r"^func\s+(?:\([^)]*\)\s*)?\w+\s*(?:\[[^\]]*\])?\s*\(",
          r"_test\.go$"),
    _lang("java", "java", [".java"], "braces", _JAVA_LIKE,
          r"(Test|Tests|IT|IntegrationTest)\.java$"),
    _lang("kotlin", "kotlin", [".kt"], "braces",
          r"^\s*(?:(?:private|public|internal|protected|override|open|suspend|inline|operator|tailrec)\s+)*"
          r"fun\s+(?:<[^>]+>\s+)?(?:[\w.]+\.)?\w+\s*\(",
          r"(Test|Tests|IT)\.kt$"),
    _lang("csharp", "csharp", [".cs"], "braces", _JAVA_LIKE, r"(Test|Tests)\.cs$"),
    _lang("rust", "rust", [".rs"], "braces",
          r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?(?:const\s+)?fn\s+\w+",
          r"_test\.rs$"),
]

_BY_EXT = {ext: lang for lang in LANGUAGES for ext in lang.extensions}
CODE_EXTENSIONS = set(_BY_EXT)


def detect_language(path):
    """Devuelve el Language del archivo, o None si no es código soportado."""
    return _BY_EXT.get(os.path.splitext(path)[1].lower())


def fence_for(path):
    lang = detect_language(path)
    return lang.fence if lang else "text"


def name_tokens(filename):
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", filename)
    return {t for t in re.split(r"[^a-zA-Z0-9]+", name.lower()) if t}


def is_test_path(path):
    """True si el archivo es un test según su carpeta, su nombre o las convenciones del lenguaje."""
    parts = [p for p in re.split(r"[\\/]+", path.lower()) if p]
    if any(p in TEST_DIRS for p in parts[:-1]):
        return True
    base = os.path.basename(path)
    lang = detect_language(path)
    if lang and lang.test_file_re.search(base):
        return True
    return bool(name_tokens(base) & TEST_TOKENS)


# ── extracción de funciones ──────────────────────────────────────────

_STRING_RE = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)""")


def _strip_noise(line, comment):
    """Quita strings y comentarios para contar llaves sin que los engañen."""
    line = _STRING_RE.sub('""', line)
    i = line.find(comment)
    return line if i < 0 else line[:i]


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def find_function_start(lines, idx, lang, lookback=80):
    """Sube desde la línea idx hasta la firma de función más cercana."""
    for i in range(idx, max(-1, idx - lookback), -1):
        if lang.function_re.search(lines[i]):
            return i
    return None


def _brace_block(lines, start, lang):
    depth, opened, block = 0, False, []
    for i in range(start, min(len(lines), start + 250)):
        block.append(lines[i])
        clean = _strip_noise(lines[i], lang.comment)
        depth += clean.count("{") - clean.count("}")
        opened = opened or "{" in clean
        if opened and depth <= 0:
            return block
        if not opened and clean.rstrip().endswith((";", ",")):
            return block if "=>" in clean else None   # flecha de una línea / declaración sin cuerpo
        if not opened and i - start >= 6:
            return None                       # firma sin cuerpo cercano (interfaz, abstracto)
    return None


def _indent_block(lines, start, lang):
    base = _indent(lines[start])
    first = start
    while first > 0 and lines[first - 1].strip().startswith("@") and _indent(lines[first - 1]) == base:
        first -= 1                            # decoradores
    end = start
    while end < min(len(lines), start + 12) and not _strip_noise(lines[end], "#").rstrip().endswith(":"):
        end += 1                              # firma en varias líneas
    if end >= min(len(lines), start + 12):
        return None
    block = lines[first:end + 1]
    header = len(block)
    for line in lines[end + 1:end + 301]:
        if line.strip() == "" or _indent(line) > base:
            block.append(line)
        else:
            break
    while block and block[-1].strip() == "":
        block.pop()
    return block if len(block) > header else None


def truncate_block(block, max_lines, lang):
    """Recorta en un límite de sentencia. En lenguajes con llaves, cierra la llave."""
    if len(block) <= max_lines:
        return block
    if lang.block_style == "indent":
        base = min((_indent(l) for l in block[1:] if l.strip()), default=0)
        cut = None
        for i, line in enumerate(block[:max_lines]):
            if i > 0 and line.strip() and _indent(line) == base:
                cut = i
        kept = block[:(cut + 1) if cut is not None else max_lines]
        return kept + [" " * base + f"{lang.comment} ..."]
    depth, cut, depth_at_cut = 0, None, 0
    for i, line in enumerate(block[:max_lines]):
        clean = _strip_noise(line, lang.comment)
        depth += clean.count("{") - clean.count("}")
        if line.strip() and line.rstrip().endswith(("}", ";")):
            cut, depth_at_cut = i, depth          # último fin de sentencia dentro del límite
    if cut is None:
        cut = max_lines - 1
        depth_at_cut = sum(_strip_noise(l, lang.comment).count("{") - _strip_noise(l, lang.comment).count("}")
                           for l in block[:max_lines])
    depth_at_cut = max(depth_at_cut, 0)
    kept = block[:cut + 1]
    closers = ["    " * (d - 1) + "}" for d in range(depth_at_cut, 0, -1)]
    return kept + ["    " * max(depth_at_cut, 1) + f"{lang.comment} ..."] + closers


def extract_function(lines, idx, path, max_lines=45):
    """Función que contiene la línea idx. Devuelve (línea_inicial, bloque) o None."""
    lang = detect_language(path)
    if lang is None or not 0 <= idx < len(lines):
        return None
    build = _indent_block if lang.block_style == "indent" else _brace_block
    search_from = idx
    for _ in range(6):                        # si la más cercana ya terminó, probamos con la anterior
        start = find_function_start(lines, search_from, lang)
        if start is None:
            return None
        block = build(lines, start, lang)
        if block:
            first = start
            if lang.block_style == "indent":
                while first > 0 and lines[first - 1].strip().startswith("@") \
                        and _indent(lines[first - 1]) == _indent(lines[start]):
                    first -= 1
            if first + len(block) > idx:
                return first, truncate_block(block, max_lines, lang)
        search_from = start - 1
        if search_from < 0:
            return None
    return None


# ── señales por lenguaje (se suman a las del CONCEPT_MAP) ────────────

EXTRA_SIGNALS = {
    "python": {
        "CONCURRENCY": ["asyncio.gather", "transaction.atomic", "select_for_update", "threading.lock", "asyncio.lock"],
        "RESILIENCE": ["tenacity", "@retry", "backoff", "pybreaker", "asyncio.timeout", "wait_for("],
        "EVENT_DRIVEN": ["celery", "aio_pika", "pika.", "confluent_kafka", "kombu"],
        "SECURITY_PITFALLS": ["passlib", "jwt.decode", "hmac.compare_digest", "secrets.token", "argon2"],
        "PERFORMANCE": ["lru_cache", "functools.cache", "select_related", "prefetch_related", "bulk_create"],
    },
    "go": {
        "CONCURRENCY": ["go func(", "sync.mutex", "sync.waitgroup", "errgroup", "sync/atomic"],
        "RESILIENCE": ["context.withtimeout", "context.withdeadline", "retry.do", "gobreaker", "time.after("],
        "EVENT_DRIVEN": ["amqp", "sarama", "nats.", "kafka-go", "watermill"],
        "SECURITY_PITFALLS": ["bcrypt.", "jwt.parse", "subtle.constanttimecompare", "x/crypto"],
        "PERFORMANCE": ["sync.pool", "bufio.", "singleflight", "lru"],
    },
    "java": {
        "CONCURRENCY": ["@transactional", "completablefuture", "executorservice", "reentrantlock", "synchronized ("],
        "RESILIENCE": ["@retryable", "resilience4j", "@circuitbreaker", "hystrix", "timeoutexception"],
        "EVENT_DRIVEN": ["@kafkalistener", "@rabbitlistener", "applicationeventpublisher", "jmstemplate"],
        "SECURITY_PITFALLS": ["@preauthorize", "securityfilterchain", "bcryptpasswordencoder", "jwtdecoder"],
        "PERFORMANCE": ["@cacheable", "caffeine", "@async", "fetchtype.lazy"],
    },
    "kotlin": {
        "CONCURRENCY": ["coroutinescope", "withcontext(", "mutex()", "supervisorscope", "@transactional"],
        "RESILIENCE": ["withtimeout(", "retry(", "resilience4j", "circuitbreaker"],
        "EVENT_DRIVEN": ["@kafkalistener", "@rabbitlistener", "sharedflow", "channel<"],
        "SECURITY_PITFALLS": ["@preauthorize", "securityfilterchain", "bcrypt"],
        "PERFORMANCE": ["@cacheable", "caffeine", "flowon("],
    },
    "csharp": {
        "CONCURRENCY": ["task.whenall", "semaphoreslim", "interlocked.", "lock (", "begintransaction"],
        "RESILIENCE": ["polly", "retryasync", "circuitbreakerasync", "cancellationtoken", "timeoutpolicy"],
        "EVENT_DRIVEN": ["masstransit", "mediatr", "servicebus", "inotificationhandler"],
        "SECURITY_PITFALLS": ["[authorize", "jwtbearer", "identityuser", "passwordhasher"],
        "PERFORMANCE": ["memorycache", "asnotracking", "valuetask", "arraypool"],
    },
    "rust": {
        "CONCURRENCY": ["tokio::spawn", "arc<mutex", "rwlock", "mpsc::", "select!"],
        "RESILIENCE": ["tokio::time::timeout", "backoff", "retry", "tower::"],
        "EVENT_DRIVEN": ["lapin", "rdkafka", "async_nats", "broadcast::"],
        "SECURITY_PITFALLS": ["argon2", "jsonwebtoken", "subtle::", "constant_time"],
        "PERFORMANCE": ["lru::", "moka", "rayon", "smallvec"],
    },
}


def extra_signals(path, category):
    """Señales específicas del lenguaje del archivo para una categoría del CONCEPT_MAP."""
    lang = detect_language(path)
    if lang is None:
        return []
    return EXTRA_SIGNALS.get(lang.name, {}).get(category, [])