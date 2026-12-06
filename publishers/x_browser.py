"""Publica un hilo en X usando el navegador, con una sesión que iniciás vos.

- Usa tu Brave (o el navegador de BROWSER_PATH). No guarda usuario ni contraseña: la sesión queda
  en el perfil del navegador (.browser_profile/), como en cualquier Chrome. Esa carpeta es tuya: NO la subas a git.
- Por defecto deja el hilo escrito y vos apretás "Post". Después te pregunta si lo publicaste.
- Publicar automáticamente (X_BROWSER_SUBMIT=1) va contra las reglas de X y arriesga tu cuenta.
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
TEXTAREA = '[data-testid="tweetTextarea_{n}"]'
ROLE_BOX = '[role="textbox"][contenteditable="true"]'       # plan B si X cambia el data-testid
ANY_BOX = TEXTAREA.format(n=0) + ", " + ROLE_BOX
ADD_BUTTON = '[data-testid="addButton"]'
POST_BUTTON = '[data-testid="tweetButton"]'
DIALOG = '[role="dialog"] '
MAX_LEN = 280


def split_thread(text):
    """'1/4 uno\\n2/4 dos' -> ['1/4 uno', '2/4 dos']"""
    return [p.strip() for p in re.split(r"\n(?=\d+/)", text.strip()) if p.strip()]


def _find_box(page, n):
    """La caja de texto número n (0 = primer tweet). Primero por data-testid, después por rol."""
    for sel in (DIALOG + TEXTAREA.format(n=n), TEXTAREA.format(n=n)):
        loc = page.locator(sel)
        if loc.count() > 0:
            return loc.first
    for scope in (DIALOG, ""):
        loc = page.locator(scope + ROLE_BOX)
        if loc.count() > n:
            return loc.nth(n)
    return None


def fill_thread(page, tweets, submit=False):
    """Escribe cada tweet en su caja. Solo hace clic en Post si submit=True."""
    for n, tweet in enumerate(tweets):
        if n > 0:
            page.click(ADD_BUTTON)
        page.wait_for_selector(ANY_BOX, timeout=15000)
        box = None
        for _ in range(10):                      # la caja nueva tarda un instante en aparecer
            box = _find_box(page, n)
            if box is not None:
                break
            page.wait_for_timeout(300)
        if box is None:
            raise RuntimeError(f"No encontré la caja de texto número {n + 1} del hilo")
        box.click()
        page.keyboard.type(tweet, delay=15)      # es un contenteditable: fill() no sirve
    if submit:
        page.click(POST_BUTTON)
        page.wait_for_selector(ANY_BOX, state="detached", timeout=20000)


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
    try:
        proc.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        proc.terminate()                      # último recurso


@contextmanager
def _launch_real_browser():
    """Abre tu Brave normal (sin banderas de automatización) y Playwright se conecta a él."""
    exe = find_browser()
    if not exe:
        raise RuntimeError("No encontré Brave. Definí BROWSER_PATH en el .env con la ruta de brave.exe")
    os.makedirs(BRAVE_PROFILE_DIR, exist_ok=True)
    proc = subprocess.Popen(browser_command(exe, BRAVE_PROFILE_DIR))
    try:
        if not wait_for_debug_port():
            raise RuntimeError("El navegador no abrió el puerto de depuración. Cerrá las ventanas de "
                               "Brave de esta herramienta y volvé a intentar.")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{DEBUG_PORT}")
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            try:
                yield context.pages[0] if context.pages else context.new_page()
            finally:
                shutdown_browser(browser, proc)      # también si algo falló: no perder tu sesión
    finally:
        if proc.poll() is None:
            proc.terminate()                         # solo si ni siquiera llegamos a conectar


def _default_launch():
    return _launch_real_browser if find_browser() else _launch_context


def publish_thread_x_browser(text, submit=None, launch=None, ask=input):
    """Devuelve True solo si el hilo quedó publicado."""
    if submit is None:
        submit = os.getenv("X_BROWSER_SUBMIT") == "1"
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
            fill_thread(page, tweets, submit)
        except Exception:
            diagnose(page)
            raise
        if submit:
            print("    [✓] Hilo enviado desde el navegador.")
            return True
        print("    [✍️] Hilo escrito en la ventana. Revisalo y apretá 'Post' vos.")
        return ask("        ¿Lo publicaste? (s/n) > ").strip().lower() == "s"