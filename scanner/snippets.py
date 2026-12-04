"""Elige el mejor snippet de un archivo: la función con más señales de ingeniería."""
import re

from .languages import detect_language, extract_function

# (patrón, puntos). Se buscan como palabras, no como texto suelto:
# "lock" no debe sumar en "block", ni "any" en "company".
SENIOR_BONUS = [(re.compile(p, re.I), pts) for p, pts in [
    (r"\btransaction|\$transaction|@transactional", 40),
    (r"\batomic", 40),
    (r"\bidempoten", 45),
    (r"\bretr(?:y|ies|yable)\b|@retry", 30),
    (r"\bcircuit", 35),
    (r"\brollback\b", 35),
    (r"promise\.all|asyncio\.gather|task\.whenall|\berrgroup|\bwaitgroup", 30),
    (r"\block\b|\bmutex|\bsemaphore|select_for_update|\bsynchronized\b", 25),
    (r"\btry\b", 10),
    (r"\bcatch\b|\bexcept\b|\brecover\(", 10),
    (r"\bthrow\b|\braise\b|\bpanic\(", 10),
    (r"\bawait\b", 8),
    (r"\basync\b", 5),
    (r"\brabbitmq|\bamqp|\bkafka", 20),
    (r"\bpublish\b|\bemit\b", 15),
    (r"\bsubscribe\b", 15),
    (r"\bcache|\bredis", 15),
    (r"\bjwt\b", 15),
    (r"\bverify", 12),
    (r"\bdecrypt|\bencrypt", 20),
    (r"\bhash\b|\bbcrypt|\bargon2", 15),
    (r"timeout|deadline", 20),
    (r"\bevent\b", 10),
]]

JUNIOR_PENALTY = [(re.compile(p, re.I | re.M), pts) for p, pts in [
    (r"\bconsole\.log\b", -15),
    (r"\bconsole\.error\b", -10),
    (r"\bprint\(", -15),
    (r"\bfmt\.print", -10),
    (r"\bsystem\.out\.print|\bprintstacktrace\b", -15),
    (r"\bconsole\.write", -15),
    (r"\bTODO\b|\bFIXME\b", -10),
    (r":\s*any\b|\bas\s+any\b|<any>", -8),
    (r"@ts-ignore", -20),
    (r"^\s*except\s*:\s*$", -25),
]]


def has_signal(content, signal):
    """True si `signal` aparece como palabra (o prefijo de palabra) y no dentro de otra."""
    return re.search(r"(?<!\w)" + re.escape(signal.lower()), content, re.I) is not None


def score_block(block, keywords=()):
    text = "\n".join(block)
    score = sum(pts for rx, pts in SENIOR_BONUS if rx.search(text))
    score += sum(pts for rx, pts in JUNIOR_PENALTY if rx.search(text))
    score += sum(15 for kw in keywords if kw.lower() in text.lower())
    if 10 <= len(block) <= 30:
        score += 20
    elif len(block) < 5:
        score -= 30
    return score


def clean_snippet(block):
    """Saca de la versión publicada los logs de debug y los comentarios de trabajo."""
    cleaned = []
    for line in block:
        if re.search(r"console\.(log|error|warn|debug)\(", line):
            continue
        if re.search(r"(//|#).*?(TODO|FIXME|PRUEBA|debug|temporal|simplificado)", line, re.I):
            continue
        cleaned.append(line)
    return cleaned


def extract_best_snippet(content, keywords, path, max_lines=45, verbose=True):
    """La función del archivo con más señales de ingeniería, o None."""
    lang = detect_language(path)
    if lang is None:
        return None
    lines = content.split("\n")
    best = None
    for i, line in enumerate(lines):
        if not lang.function_re.search(line):
            continue
        found = extract_function(lines, i, path, max_lines)
        if not found:
            continue
        first, block = found
        if len(block) < 4:
            continue
        score = score_block(block, keywords)
        if score > 0 and (best is None or score > best[0]):
            best = (score, first, block)
    if best is None:
        return None
    score, first, block = best
    if verbose:
        print(f"        [✓] Mejor snippet: línea {first + 1}, score={score}, {len(block)} líneas")
    return "\n".join(clean_snippet(block)).strip()