"""Publica un hilo en X usando el navegador, con una sesión que iniciás vos.

- Usa tu Brave (o el navegador de BROWSER_PATH). No guarda usuario ni contraseña: la sesión queda
  en el perfil del navegador (.browser_profile/), como en cualquier Chrome. Esa carpeta es tuya: NO la subas a git.
- Escribe el hilo en la ventana y se detiene. Vos lo revisás y, cuando contestás "s" en la terminal,
  el script presiona el botón de publicar ("Post", o "Post all" si es un hilo). Nunca publica sin tu confirmación.
- Usar la web de X de forma automatizada puede ir contra sus reglas: por eso cada publicación necesita tu "s".
"""
import os
import re
import shutil
import subprocess
import time
import urllib.request
from contextlib import contextmanager

PROFILE_DIR = os.path.join(".browser_profile", "x")            # Chromium de Playwright (plan B)
BRAVE_PROFILE_DIR = os.path.join(".browser_profile", "brave")  # tu Brave, con su propia sesión
DEBUG_PORT = 9222
COMPOSE_URL = "https://x.com/compose/post"
TEXTAREA = 'textarea[aria-label="What\'s happening?"]'
ROLE_BOX = '[role="textbox"][contenteditable="true"]'       # plan B si X cambia el data-testid
ANY_BOX = TEXTAREA.format(n=0) + ", " + ROLE_BOX
# Busca el botón que está justo antes del botón Post
ADD_BUTTON = '[role="dialog"] button:has-text("Post") >> xpath=preceding-sibling::button[1]'
POST_BUTTON = '[role="dialog"] button:has-text("Post"):not([disabled])'
DIALOG = '[role="dialog"] '
MAX_LEN = 280


def split_thread(text):
    """'1/4 uno\\n2/4 dos' -> ['1/4 uno', '2/4 dos']"""
    return [p.strip() for p in re.split(r"\n(?=\d+/)", text.strip()) if p.strip()]


def _find_box(page, n):
    # Primero intenta con el selector de aria-label, tomando el nth
    loc = page.locator(DIALOG + "textarea[aria-label=\"What's happening?\"]")
    if loc.count() > n:
        return loc.nth(n)
    # Respaldo: cualquier textarea dentro del diálogo
    loc = page.locator(DIALOG + 'textarea')
    if loc.count() > n:
        return loc.nth(n)
    return None

def _fill_box(page, box, tweet):
    box.click()
    page.keyboard.type(tweet, delay=15)
    page.wait_for_timeout(500)
    
    # Verificar si el botón Post se habilitó
    post_btn = page.locator('[role="dialog"] button:has-text("Post")')
    if post_btn.count() > 0 and post_btn.first.is_disabled():
        # Fallback: forzar evento paste
        page.evaluate("""(text) => {
            const box = document.querySelector('textarea[aria-label="What\\'s happening?"]');
            if (!box) return;
            box.focus();
            const dt = new DataTransfer();
            dt.setData('text/plain', text);
            box.dispatchEvent(new ClipboardEvent('paste', {
                clipboardData: dt, bubbles: true, cancelable: true
            }));
        }""", tweet)
        page.wait_for_timeout(500)

def _press_post(page):
    """Presiona el botón de publicar del diálogo ("Post", o "Post all" cuando es un hilo) y espera
    a que el diálogo se cierre. Se espera la caja DEL DIÁLOGO: la de la página de inicio sigue ahí."""
    page.click(POST_BUTTON)
    page.wait_for_selector(DIALOG + "textarea", state="detached", timeout=20000)


def fill_thread(page, tweets, submit=False):
    for n, tweet in enumerate(tweets):
        page.wait_for_selector(ANY_BOX, timeout=15000)
        
        box = None
        for _ in range(10):
            box = _find_box(page, n)
            if box is not None:
                break
            page.wait_for_timeout(300)
            
        if box is None:
            raise RuntimeError(f"No encontré la caja de texto número {n + 1} del hilo")

        _fill_box(page, box, tweet)

        # Si NO es el último tweet, hacer clic en el botón "+"
        if n < len(tweets) - 1:
            # Usamos el aria-label exacto descubierto en el diagnóstico
            add_btn = page.locator('[role="dialog"] button[aria-label="Add another post"]')
            
            try:
                add_btn.wait_for(state="visible", timeout=5000)
                add_btn.click()
                page.wait_for_timeout(800) # Dar tiempo a que X cree la nueva caja
            except Exception as e:
                print("\n[⚠️] No se pudo hacer clic en el botón '+'. Diagnóstico de botones visibles:")
                botones = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('[role="dialog"] button'))
                        .filter(b => b.offsetParent !== null)
                        .map(b => ({
                            texto: b.innerText.trim(),
                            ariaLabel: b.getAttribute('aria-label'),
                        }));
                }""")
                for btn in botones:
                    print(f"  - Texto: '{btn['texto']}', aria-label: '{btn['ariaLabel']}'")
                raise e

    if submit:
        _press_post(page)

def diagnose(page, shot=os.path.join(".browser_profile", "debug_x.png")):
    """Muestra qué hay en la página, para entender por qué no se encuentra la caja de texto."""
    try:
        print(f"        url:      {page.url}")
        print(f"        título:   {page.title()}")
        ids = page.eval_on_selector_all("[data-testid]", "els => [...new Set(els.map(e => e.dataset.testid))]")
        print(f"        data-testid ({len(ids)}): {', '.join(sorted(ids)[:50])}")
        for sel in ('[role="textbox"]', '[contenteditable="true"]', '[role="dialog"]'):
            print(f"        {sel}: {page.locator(sel).count()}")
        page.screenshot(path=shot)
        print(f"        captura local: {shot}")
    except Exception as e:
        print(f"        (no se pudo diagnosticar: {e})")

def _open_compose(page, retries=3):
    """Va a la pantalla de redacción sin pisar una navegación que ya está en curso."""
    for attempt in range(retries):
        try:
            if "/compose/post" not in page.url:
                page.goto(COMPOSE_URL, wait_until="domcontentloaded")
            return
        except Exception as e:                      # Playwright lanza su propio tipo de error
            if "interrupted by another navigation" in str(e) and attempt < retries - 1:
                page.wait_for_timeout(1500)         # la otra navegación termina y volvemos a mirar la URL
                continue
            raise


def _compose_ready(page, timeout=8000):
    """True si la caja de texto de X apareció (o sea: hay sesión iniciada)."""
    try:
        page.wait_for_selector(ANY_BOX, timeout=timeout)
        return True
    except Exception:
        return False


@contextmanager
def _launch_context():
    from playwright.sync_api import sync_playwright
    os.makedirs(PROFILE_DIR, exist_ok=True)
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            PROFILE_DIR, headless=False, viewport={"width": 1100, "height": 900})
        try:
            yield context.pages[0] if context.pages else context.new_page()
        finally:
            context.close()


def find_browser(env=None, exists=os.path.exists, which=shutil.which):
    """Ruta de Brave (o del navegador que indiques en BROWSER_PATH). None si no lo encuentra."""
    env = os.environ if env is None else env
    custom = env.get("BROWSER_PATH")
    if custom:
        return custom if exists(custom) else None
    candidates = [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        "/usr/bin/brave-browser", "/usr/bin/brave", "/snap/bin/brave",
    ]
    if env.get("LOCALAPPDATA"):
        candidates.insert(0, os.path.join(env["LOCALAPPDATA"], "BraveSoftware", "Brave-Browser",
                                          "Application", "brave.exe"))
    for path in candidates:
        if exists(path):
            return path
    return which("brave") or which("brave-browser")


def browser_command(exe, profile_dir, port=DEBUG_PORT, url=COMPOSE_URL):
    """Comando para abrir tu navegador con el puerto de depuración y un perfil propio."""
    return [exe, f"--remote-debugging-port={port}", f"--user-data-dir={os.path.abspath(profile_dir)}",
            "--no-first-run", "--no-default-browser-check", url]


def wait_for_debug_port(port=DEBUG_PORT, timeout=25, fetch=None, sleep=time.sleep, clock=time.monotonic):
    """Espera a que el navegador responda en el puerto de depuración."""
    fetch = fetch or (lambda url: urllib.request.urlopen(url, timeout=2).status)
    deadline = clock() + timeout
    while clock() < deadline:
        try:
            if fetch(f"http://127.0.0.1:{port}/json/version") == 200:
                return True
        except OSError:
            pass
        sleep(0.5)
    return False


def shutdown_browser(browser, proc, wait=15):
    """Cierra el navegador como lo haría el usuario, para que guarde las cookies (la sesión) antes de salir.
    Matarlo de golpe en Windows puede perder la sesión recién iniciada."""
    try:
        browser.new_browser_cdp_session().send("Browser.close")
    except Exception:
        pass                                  # si el navegador ya se estaba cerrando, la conexión se corta
    if proc is None:
        return                                # lo abrió otra corrida: no hay proceso nuestro que esperar
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        proc.terminate()                      # último recurso


def _spawn_browser(cmd):
    """Abre el navegador desacoplado de esta terminal, para que siga abierto cuando el script termine."""
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return subprocess.Popen(cmd, creationflags=flags)
    return subprocess.Popen(cmd, start_new_session=True)


def _close_when_done():
    """Por defecto el navegador queda abierto al terminar. X_BROWSER_CLOSE=1 lo cierra solo."""
    return os.getenv("X_BROWSER_CLOSE") == "1"


@contextmanager
def _launch_real_browser():
    """Abre tu Brave normal (sin banderas de automatización) y Playwright se conecta a él.
    Al terminar, el navegador queda abierto (salvo X_BROWSER_CLOSE=1): solo se corta la conexión."""
    exe = find_browser()
    if not exe:
        raise RuntimeError("No encontré Brave. Definí BROWSER_PATH en el .env con la ruta de brave.exe")

    proc = None
    if not wait_for_debug_port(timeout=1):         # si ya hay un Brave de esta herramienta abierto, se reutiliza
        os.makedirs(BRAVE_PROFILE_DIR, exist_ok=True)
        proc = _spawn_browser(browser_command(exe, BRAVE_PROFILE_DIR))
        if not wait_for_debug_port():
            if proc.poll() is None:
                proc.terminate()
            raise RuntimeError("El navegador no abrió el puerto de depuración. Cerrá las ventanas de "
                               "Brave de esta herramienta y volvé a intentar.")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        # Reutiliza la pestaña de X si ya hay una; si no, abre una nueva (no toca las demás pestañas).
        page = next((pg for pg in context.pages if "x.com" in pg.url), None) or context.new_page()
        try:
            yield page
        finally:
            if _close_when_done():
                _close_tab(page)
                shutdown_browser(browser, proc)
            # si no: el navegador y la pestaña quedan como están; Playwright se desconecta al salir

def _default_launch():
    return _launch_real_browser if find_browser() else _launch_context

def _close_tab(page):
    """Cierra la pestaña actual sin cerrar el navegador entero."""
    try:
        page.close()
    except Exception as e:
        print(f"        (no se pudo cerrar la pestaña: {e})")

def publish_thread_x_browser(text, launch=None, ask=input):
    """Escribe el hilo y, cuando lo confirmás, presiona el botón de publicar.
    Devuelve True solo si el hilo quedó publicado."""
    tweets = split_thread(text)
    too_long = [i for i, t in enumerate(tweets, 1) if len(t) > MAX_LEN]
    if not tweets or too_long:
        print(f"    [❌] Hilo inválido para X (vacío o tweets de más de {MAX_LEN}: {too_long})")
        return False

    with (launch or _default_launch())() as page:
        _open_compose(page)
        if not _compose_ready(page):
            print("    [🔐] Iniciá sesión en la ventana del navegador (la sesión se guarda en .browser_profile).")
            ask("        Cuando termines, volvé acá y apretá Enter > ")
            _open_compose(page)
            if not _compose_ready(page, timeout=20000):
                print("    [❌] No apareció la caja de texto de X. ¿Iniciaste sesión? ¿Cambió la interfaz?")
                diagnose(page)
                return False

        try:
            fill_thread(page, tweets)
        except Exception:
            diagnose(page)
            raise

        print("    [✍️] Hilo escrito en la ventana. Revisalo.")
        answer = ask("        ¿Publicar? s = publicar ahora · p = ya lo publiqué yo · otra tecla = no > ").strip().lower()
        if answer == "p":
            return True
        if answer != "s":
            return False
        try:
            _press_post(page)
        except Exception as e:
            print(f"    [⚠️] No pude confirmar la publicación: {e}")
            return ask("        Revisá X. ¿Se publicó? (s/n) > ").strip().lower() == "s"
        print("    [✓] Hilo publicado desde el navegador.")
        return True