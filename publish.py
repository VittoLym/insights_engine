"""Publica SOLO los kits aprobados. Sin --confirm es un ensayo (no envía nada)."""
import argparse
import os
import time
from datetime import datetime, timezone

from kits import list_kits, save_kit


# Cada publisher recibe el kit entero y devuelve True solo si quedó publicado.
def _bluesky(kit):
    from publishers.bluesky_publisher import publish_thread_bluesky
    return publish_thread_bluesky(kit["x_thread"])


def _x_api(kit):
    from publishers.x_publisher import publish_thread_x
    return publish_thread_x(kit["x_thread"])


def _x_browser(kit):
    from publishers.x_browser import publish_thread_x_browser
    return publish_thread_x_browser(kit["x_thread"])


def _linkedin(kit):
    from publishers.linkedin_publisher import get_first_png, post_to_linkedin
    image = get_first_png(os.path.dirname(kit["_path"]))
    return post_to_linkedin(kit.get("linkedin_post", ""), image)


def _load_publishers():
    return {"bluesky": _bluesky, "x": _x_api, "x-browser": _x_browser, "linkedin": _linkedin}


def run(platforms, confirm=False, limit=1, gap=60):
    pubs = _load_publishers()
    unknown = [p for p in platforms if p not in pubs]
    if unknown:
        print(f"Plataforma desconocida: {', '.join(unknown)}. Disponibles: {', '.join(sorted(pubs))}.")
        return 0
    done = 0
    for kit in list_kits(["approved", "published"]):
        pending = [p for p in platforms if p not in kit["published"]]
        if not pending:
            continue
        if done >= limit:
            break
        label = f"{kit['project']} | {kit['file']}"
        for p in pending:
            if not confirm:
                print(f"[ENSAYO] publicaría en {p}: {label}")
                continue
            try:
                ok = pubs[p](kit)
            except Exception as e:
                print(f"[❌] {p}: {e}")
                continue
            if ok is not True:
                print(f"[❌] {p}: el publisher no confirmó la publicación")
                continue
            kit["published"][p] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            kit["status"] = "published"
            save_kit(kit)          # se guarda al instante: una re-ejecución no repite
            print(f"[✅] {p}: {label}")
        done += 1
        if confirm and done < limit:
            time.sleep(gap)
    if done == 0:
        print("No hay kits aprobados para publicar en esas plataformas.")
    return done


def main():
    ap = argparse.ArgumentParser(description="Publica los kits aprobados")
    ap.add_argument("--platforms", default="bluesky", help="coma: bluesky,x,x-browser,linkedin")
    ap.add_argument("--confirm", action="store_true", help="publicar de verdad (sin esto es un ensayo)")
    ap.add_argument("--limit", type=int, default=1, help="máximo de kits por corrida")
    ap.add_argument("--gap", type=int, default=60, help="segundos entre kits")
    a = ap.parse_args()
    run([p.strip() for p in a.platforms.split(",")], a.confirm, a.limit, a.gap)


if __name__ == "__main__":
    main()