import argparse
import json
import os
import re
import time
from datetime import datetime
from gemini_adp import (
    generate_visual_prompts,
    generate_x_thread,
    refine_post,
)
from kits import save_kit_json
from publishers.linkedin_publisher import get_first_png
from render import (
    generate_code_image,
    trim_snippet_for_rayso,
)
from notes import load_notes, project_name, resolve_note
from scanner.audit import audit_post
from scanner.repo_scanner import analyze_repo, audit_seniority
from scanner.languages import extra_signals, fence_for
from scanner.snippets import has_signal, extract_best_snippet
CONCEPT_MAP = {
    "CONCURRENCY": {
        "signals": ["transaction", "lock", "decrement", "atomic"],
        "extract_keywords": ["$transaction", "tx.", "decrement", "updateMany", "isolationLevel"],
        "series": "Serie 1: Real-World Concurrency",
        "seniority_weight": 8,
        "description": "Handling race conditions and data integrity in high-traffic systems."
    },
    "RESILIENCE": {
        "signals": ["retry", "circuitbreaker", "timeout", "idempotency", "backoff"],
        "extract_keywords": ["idempotency", "IdempotencyKey", "catch", "throw new", "RetryStrategy"],
        "series": "Serie 2: Resilient Architecture",
        "seniority_weight": 10,
        "description": "How to build systems that survive partial failures."
    },
    "EVENT_DRIVEN": {
        "signals": ["rabbitmq", "pubsub", "emit", "listener", "kafka", "amqp", "eventpattern"],
        "extract_keywords": ["@EventPattern", "Transport.RMQ", "client.emit", "Payload", "Ctx"],
        "series": "Serie 3: Event-Driven Patterns",
        "seniority_weight": 9,
        "description": "Decoupling services using asynchronous message brokers."
    },
    "SECURITY_PITFALLS": {
        "signals": ["jwt", "refresh", "authenticat", "authoriz", "guard", "session", "bcrypt"],
        "extract_keywords": ["@UseGuards", "JwtService", "validatePayload", "PassportStrategy", "canActivate"],
        "series": "Serie 4: Security Deep-Dives",
        "seniority_weight": 7,
        "description": "Securing APIs beyond the basic authentication tutorials."
    },
    "PERFORMANCE": {
        "signals": ["cache", "redis", "warmup", "optimization"],
        "extract_keywords": ["RedisService", "cacheManager", "setex", "ttl", "cluster"],
        "series": "Serie 5: High-Performance Backend",
        "seniority_weight": 8,
        "description": "Scaling throughput and reducing latency with strategic caching."
    }
}

TARGET_KEYWORDS = [
    "idempotency",
    "rabbitmq",
    "guard",
    "jwt",
    "prisma",
    "transaction",
]

MAX_SNIPPET_LINES = 15
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN")
PERSON_URN   = os.getenv("URN_PERSON")
TIMEOUT = 20
ENABLE_DIAGRAM = False   # se activa cuando el diagrama se genere desde el código real
stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
def save_media_kit(index, post_data, linked_post, x_thread, visuals):
    date_str = datetime.now().strftime("%Y-%m-%d")
    topic_slug = post_data['topic'].replace(" ", "_").replace(":", "").lower()
    folder_name = f"content_factory/Kit_{index+1}_{topic_slug}_{date_str}"
    
    if not os.path.exists(folder_name):
        os.makedirs(folder_name)

    # 1. Guardar archivos de texto
    with open(f"{folder_name}/linkedin.md", 'w', encoding='utf-8') as f:
        f.write(linked_post)
    with open(f"{folder_name}/x_thread.md", 'w', encoding='utf-8') as f:
        f.write(x_thread)

    # 2. GENERACIÓN AUTOMÁTICA DE IMÁGENES
    # Generamos la imagen del código (Authority Shot)
    clean_snippet = trim_snippet_for_rayso(post_data["snippet"], max_lines=45)
    language=fence_for(post_data["file"])
    generate_code_image(clean_snippet, folder_name, title=os.path.basename(post_data["file"]), language=language)
    
    # Generamos el diagrama (System Design Insight)
    if ENABLE_DIAGRAM:
        (post_data["topic"], folder_name)
        
    return folder_name

def extract_snippet(file_path):
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        best_start = -1
        
        for i, line in enumerate(lines):
            for sp,config in CONCEPT_MAP.items():
                if any(kw.lower() in line.lower() for kw in config["extract_keywords"]):
                    if 'import' not in line:
                        best_start = i
                        break

        if best_start == -1:
            return None # Si no hay nada interesante, no generamos kit basura

        snippet_lines = []
        brace_count = 0
        found_first_brace = False
        
        for j in range(best_start, len(lines)):
            current_line = lines[j]
            snippet_lines.append(current_line)
            
            brace_count += current_line.count("{")
            brace_count -= current_line.count("}")
            
            if "{" in current_line:
                found_first_brace = True
            
            # Si el bloque se cierra o nos pasamos de largo, cortamos
            if (found_first_brace and brace_count <= 0) or len(snippet_lines) > 20:
                break
                
        return "".join(snippet_lines)

    except Exception:
        return None

def format_for_ray(snippet):
    snippet = snippet.strip()

    # limpiar espacios excesivos
    snippet = re.sub(r"\n{3,}", "\n\n", snippet)

    return snippet

def calculate_score(snippet, keywords):
    score = 0
    lines = snippet.split('\n')
    lower_snippet = snippet.lower()

    # 1. PESO POR KEYWORDS (RELEVANCIA)
    for kw in keywords:
        # Multiplicamos por la cantidad de veces que aparece la keyword
        score += lower_snippet.count(kw.lower()) * 15

    # 2. BONUS POR "SENIORITY SIGNALS" (DENSIDAD TÉCNICA)
    senior_signals = {
        "$transaction": 50,  # Esto es oro puro para el algoritmo
        "await promise.all": 40,
        "try": 20,
        "catch": 20,
        "verifyasync": 25,
        "updateMany": 30,
        "ReturnType": 35,    # Tipado avanzado
        "Injectable": -10,   # Bajamos puntos si es solo una definición de clase
    }

    for signal, bonus in senior_signals.items():
        if signal.lower() in lower_snippet:
            score += bonus

    # 3. PENALIZACIÓN POR "CÓDIGO BASURA"
    if "import {" in lower_snippet and len(lines) < 10:
        score -= 100  # Matamos los snippets que son solo imports
    
    # 4. EL "DULCE" DE LA LONGITUD
    # Un snippet de entre 12 y 22 líneas es el tamaño perfecto para un carrusel
    if 12 <= len(lines) <= 22:
        score += 40
    elif len(lines) > 25:
        score -= 30 # Muy largo se vuelve aburrido

    return score

def generate_hook(snippet, file_path):
    if "idempotency" in snippet.lower():
        return "Your API is charging users twice and you don't even know it."

    if "rabbitmq" in snippet.lower():
        return "Your microservices are tightly coupled and will fail together."

    if "guard" in snippet.lower():
        return "Your API is probably exposed right now."

    return f"Most developers ignore what happens inside {os.path.basename(file_path)}."

def generate_carousel(snippet, hook, file_path):
    return {
        "slides": [
            {
                "title": hook,
                "subtitle": "Distributed systems fail. Your code must not."
            },
            {
                "title": "The Problem",
                "content": "Retries happen automatically.\nYour system executes the same request twice."
            },
            {
                "title": "The Impact",
                "content": "• Double charges\n• Data inconsistency\n• Broken state"
            },
            {
                "title": "Reality",
                "content": "Exactly-once delivery is a myth.\nYou get at-least-once."
            },
            {
                "title": "The Fix",
                "content": "Use idempotency keys."
            },
            {
                "title": "Implementation",
                "content": snippet
            },
            {
                "title": "Pro Tip",
                "content": "Enforce idempotency at DB level.\nNot in application logic."
            },
            {
                "title": "Final Thought",
                "content": "If your system can't handle retries,\nyou don't have a scalable system."
            }
        ],
        "rayso": {
            "theme": "midnight",
            "language": "typescript",
            "code": snippet
        },
        "caption": f"{hook}\n\nBreak your system before production does.\n\n#backend #microservices #softwarearchitecture"
    }

def save_output(data):
    with open("carousels.json", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    print("✅ carousels.json generated")

def score_file(path):
    score = 0
    weights = {"service": 5, "guard": 4, "prisma": 4, "controller": 2, "dto": 1}
    for key, val in weights.items():
        if key in path.lower(): score += val
    if any(core in path.lower() for core in ["order", "payment", "auth"]):
        score += 3
    return score

def calculate_post_score(findings, content):
    score = 0
    # Seniority: ¿Usa patrones complejos?
    score += len(findings) * 5 
    # Technical Depth: ¿El archivo es largo y complejo o es un boilerplate?
    if len(content) > 1000: score += 10 
    return score

def is_valid_output(text):
    banned_phrases = ["503", "UNAVAILABLE", "API Error", "limit reached"]
    return not any(phrase in text for phrase in banned_phrases)

def generate_pro_drafts(top_files: list) -> list:
    drafts = []
    seen_topics = set()

    for file_data in top_files:
        path = file_data["path"]
        content = file_data["content"]
        score = file_data.get("score", 0)

        for category, config in CONCEPT_MAP.items():
            signals = config["signals"] + extra_signals(path, category)
            found_signals = [s for s in signals if has_signal(content, s)]

            if not found_signals:
                continue

            dedup_key = f"{category}_{os.path.basename(path)}"
            if dedup_key in seen_topics:
                continue
            seen_topics.add(dedup_key)

            keywords = config["extract_keywords"] + extra_signals(path, category)
            relevant_snippet = extract_best_snippet(content, keywords, path)

            # 👇 ESTO FALTABA
            drafts.append({
                "topic": config.get("topic", category),
                "file": path,
                "snippet": relevant_snippet,
                "signals": found_signals,
                "score": score,
            })

    ordered = sorted(drafts, key=lambda x: x["score"], reverse=True)
    result, used_series, used_files = [], set(), set()

    for d in ordered:
        if d["topic"] in used_series or d["file"] in used_files:
            continue
        used_series.add(d["topic"])
        used_files.add(d["file"])
        result.append(d)

    return result

def parse_args():
    p = argparse.ArgumentParser(description="Convierte un repo en contenido para redes")
    p.add_argument("--repo", required=True, help="URL de GitHub o path local")
    p.add_argument("--top-n", type=int, default=5, help="Archivos a analizar")
    p.add_argument("--kits", type=int, default=4, help="Cantidad de kits a generar")
    p.add_argument("--note", default=None,
               help="1-2 frases tuyas sobre este proyecto: el problema más difícil, qué decidiste")
    return p.parse_args()

if __name__ == "__main__":
    args = parse_args()
    SOURCE = 'https://github.com/VittoLym/Scalable_ecommerce_api'
    
    print("[+] Step 1: Analyzing Repository...")
    data = analyze_repo(args.repo, top_n=args.top_n)
    print("[+] Step 2: Running Seniority Audit...")
    points, rank, details = audit_seniority(data)
    print(f"    RANK: {rank} ({points} pts)")
    for d in details:
        print(f"    {d}")
    print("[+] Step 3: Generating Targeted Insights...")
    drafts = generate_pro_drafts(data["top_files"])
    if drafts:

        top_drafts = drafts[:4]
        print(f"[+] Step 4: Building {len(top_drafts)} Automated Media Kits...")
        failures = 0
        for i, post_data in enumerate(top_drafts):
            print(f"    [>] Processing Kit {i+1}...")
            project = project_name(args.repo)
            notes = load_notes(project)
            note = resolve_note(args.note, notes, post_data["file"])
            if args.note:
                print("    [📝] Usando --note para todos los kits.")
            elif notes:
                print(f"    [📝] Notas de {project}: general + {len(notes.files)} archivo(s).")
            else:
                print(f"    [ℹ️] Sin notas para {project}. Podés crear notes/{project}.md con: python notes.py --repo {args.repo}")
            linked_post = refine_post(
                topic=post_data["topic"],
                snippet=post_data["snippet"],
                file_path=post_data["file"],
                project=project,
                author_note=note,
            )
            if not linked_post:
                failures += 1
                print(f"    [⚠️] Kit {i+1} omitido: no se pudo generar el post (revisá modelos y keys).")
                if failures >= 2:
                    print("    [⛔] 2 fallos seguidos: corto el pipeline para no gastar cuota.")
                    break
                continue
            failures = 0
            time.sleep(2)

            x_thread = generate_x_thread(post_data['topic'], linked_post)
            if not x_thread:
                print("    [⚠️] Hilo de X no generado; el kit se guarda solo con el post de LinkedIn.")
                x_thread = "(hilo no generado)"
            warnings = audit_post(linked_post + "\n" + (x_thread or ""), post_data["snippet"], note, post_data["file"])
            post_data(["snippet"], args.note, post_data["file"])
            if warnings:
                print("    [🔎] Revisar antes de publicar:")
                for w in warnings:
                    print(f"         - {w}")
            visuals = generate_visual_prompts(post_data['topic'], post_data['snippet'])
            path = save_media_kit(i, post_data, linked_post, x_thread, visuals)
            save_kit_json(path, repo=args.repo, project=project, post_data=post_data,
              linkedin_post=linked_post, x_thread=x_thread, warnings=warnings)
            print(f"    [✓] Kit {i+1} saved to: {path}")
            # (publicación: la dejamos comentada hasta la Fase 1)
            time.sleep(5)  # Cooldown
            pngPath = get_first_png(path)
            #publish_linkedin(linked_post,[pngPath])
            #publish_thread_bluesky(x_thread)
            #time.sleep(3)
            #publish_thread_x(x_thread)
            #time.sleep(3)
            #publish_devto(
            #    topic=post_data['topic'],
            #    linkedin_post=linked_post,
            #    snippet=post_data['snippet'],
            #    series_name=post_data['topic'],  # ya tiene el nombre de la serie
            #    signals=post_data['signals'],
            #    published=True
            #)
            time.sleep(5) # Cooldown
        print("\n[#] PIPELINE COMPLETE. Content factory is ready.")
