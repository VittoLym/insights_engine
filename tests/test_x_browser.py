import contextlib
import io
import subprocess
import sys
import types
from contextlib import contextmanager

import pytest

from publishers import x_browser
from publishers.x_browser import fill_thread, publish_thread_x_browser, split_thread

THREAD = "1/3 primero\n2/3 segundo\n3/3 ¿tercero?"
ARIA_BOX = '[role="dialog"] textarea[aria-label="What\'s happening?"]'
ANY_TEXTAREA = '[role="dialog"] textarea'
POST_ANY = '[role="dialog"] button:has-text("Post")'
ADD_ANOTHER = '[role="dialog"] button[aria-label="Add another post"]'


# ── páginas simuladas ────────────────────────────────────────────────

class FakeKeyboard:
    def __init__(self, actions):
        self.actions = actions

    def type(self, text, delay=0):
        self.actions.append(("type", text))


class FakeLocator:
    def __init__(self, page, kind, count=1, index=0):
        self.page, self.kind, self._count, self.index = page, kind, count, index

    def count(self):
        return self._count

    @property
    def first(self):
        return FakeLocator(self.page, self.kind, self._count, 0)

    def nth(self, i):
        return FakeLocator(self.page, self.kind, self._count, i)

    def is_disabled(self):
        return self.page.post_disabled

    def wait_for(self, state="visible", timeout=0):
        if not self.page.add_visible():
            raise TimeoutError("el botón + no apareció")

    def click(self):
        self.page.actions.append(("click", f"{self.kind}#{self.index}"))
        if self.kind == "add":
            self.page.box_count += 1


class FakePage:
    """Simula la ventana de redacción de X (interfaz con textarea) sin abrir ningún navegador."""

    def __init__(self, logged_in=True, aria_box=True, add_button=True, post_disabled=False,
                 post_disappears=True, goto_failures=0, url="about:blank"):
        self.actions = []
        self.keyboard = FakeKeyboard(self.actions)
        self.logged_in, self.aria_box, self.has_add = logged_in, aria_box, add_button
        self.post_disabled, self.post_disappears = post_disabled, post_disappears
        self.goto_failures, self.url = goto_failures, url
        self.box_count = 1

    def add_visible(self):
        return self.has_add and bool(self.kinds("type"))

    def goto(self, url, wait_until="load"):
        self.actions.append(("goto", url))
        if self.goto_failures:
            self.goto_failures -= 1
            raise RuntimeError(f'Page.goto: Navigation to "{url}" is interrupted by another navigation to "{url}"')
        self.url = url

    def wait_for_timeout(self, ms):
        self.actions.append(("pause", ms))

    def locator(self, selector):
        if selector == ARIA_BOX:
            return FakeLocator(self, "aria", self.box_count if self.aria_box else 0)
        if selector == ANY_TEXTAREA:
            return FakeLocator(self, "box", self.box_count)
        if selector == POST_ANY:
            return FakeLocator(self, "post")
        if selector == ADD_ANOTHER:
            return FakeLocator(self, "add")
        return FakeLocator(self, "other", 0)

    def wait_for_selector(self, selector, timeout=0, state="visible"):
        self.actions.append(("wait", selector, state))
        if state == "visible" and not self.logged_in:
            raise TimeoutError("no apareció la caja de texto")
        if state == "detached" and not self.post_disappears:
            raise TimeoutError("la caja no desapareció")

    def click(self, selector):
        self.actions.append(("click", selector))

    def evaluate(self, script, arg=None):
        self.actions.append(("evaluate", arg))
        if "querySelectorAll" in script:          # el diagnóstico de botones visibles
            return [{"texto": "Post", "ariaLabel": None}, {"texto": "", "ariaLabel": "Add media"}]
        return None

    def title(self):
        return "Home / X"

    def eval_on_selector_all(self, selector, expression):
        return ["SearchBox_Search_Input", "premium-signup-tab"]

    def screenshot(self, path=""):
        self.actions.append(("screenshot", path))

    def kinds(self, kind):
        return [a for a in self.actions if a[0] == kind]


def launcher(page):
    @contextmanager
    def launch():
        yield page
    return launch


def answers(*replies):
    it = iter(replies)
    return lambda prompt="": next(it)


def asking(page, *replies):
    """Como answers, pero deja constancia en la página de cuándo se preguntó."""
    it = iter(replies)

    def ask(prompt=""):
        page.actions.append(("ask", prompt))
        return next(it)
    return ask


POST_CLICK = '[role="dialog"] button:has-text("Post"):not([disabled])'


def post_clicks(page):
    return [a for a in page.actions if a[0] == "click" and a[1] == POST_CLICK]


def captured(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args, **kwargs)
    return result, buf.getvalue()


# ── separar el hilo ──────────────────────────────────────────────────

def test_thread_is_split_into_its_tweets():
    assert split_thread(THREAD) == ["1/3 primero", "2/3 segundo", "3/3 ¿tercero?"]


def test_a_single_text_is_one_tweet():
    assert split_thread("solo un tweet") == ["solo un tweet"]


# ── cajas de texto ───────────────────────────────────────────────────

def test_the_box_is_found_by_its_aria_label_first():
    box = x_browser._find_box(FakePage(), 0)
    assert box.kind == "aria"


def test_any_textarea_in_the_dialog_is_the_fallback():
    box = x_browser._find_box(FakePage(aria_box=False), 0)
    assert box.kind == "box"


def test_the_nth_box_is_returned_and_a_missing_one_is_none():
    page = FakePage()
    page.box_count = 2
    assert x_browser._find_box(page, 1).index == 1
    assert x_browser._find_box(page, 2) is None


# ── escribir el hilo ─────────────────────────────────────────────────

def test_each_tweet_is_typed_in_its_own_box_in_order():
    page = FakePage()
    fill_thread(page, ["uno", "dos", "tres"])
    assert [a[1] for a in page.kinds("type")] == ["uno", "dos", "tres"]
    assert [a[1] for a in page.kinds("click") if a[1].startswith("aria#")] == ["aria#0", "aria#1", "aria#2"]


def test_the_add_another_post_button_is_clicked_between_tweets_but_not_after_the_last():
    page = FakePage()
    fill_thread(page, ["uno", "dos", "tres"])
    assert len([a for a in page.kinds("click") if a[1].startswith("add#")]) == 2


def test_a_single_tweet_never_looks_for_the_add_button():
    page = FakePage()
    fill_thread(page, ["uno"])
    assert not [a for a in page.kinds("click") if a[1].startswith("add#")]


def test_post_is_not_clicked_unless_submit_is_on():
    page = FakePage()
    fill_thread(page, ["uno", "dos"])
    assert [a for a in page.kinds("click") if "not([disabled])" in a[1]] == []


def test_submit_clicks_the_enabled_post_button_of_the_dialog_and_waits_for_the_dialog_to_close():
    page = FakePage()
    fill_thread(page, ["uno", "dos"], submit=True)
    assert [a[1] for a in page.kinds("click") if "not([disabled])" in a[1]] == [x_browser.POST_BUTTON]
    assert page.kinds("wait")[-1] == ("wait", '[role="dialog"] textarea', "detached")


def test_if_post_stays_disabled_after_typing_the_text_is_pasted_as_a_fallback():
    page = FakePage(post_disabled=True)
    fill_thread(page, ["uno"])
    assert page.kinds("evaluate") == [("evaluate", "uno")]


def test_a_missing_add_button_prints_the_visible_buttons_and_raises():
    page = FakePage(add_button=False)
    with pytest.raises(TimeoutError):
        _, out = captured(fill_thread, page, ["uno", "dos"])
    _, out = captured(lambda: _swallow(fill_thread, page, ["uno", "dos"]))
    assert "Add media" in out and "aria-label" in out


def _swallow(fn, *args):
    try:
        fn(*args)
    except Exception:
        pass


def test_a_missing_box_raises_a_clear_error_after_waiting():
    page = FakePage()
    page.box_count = 0
    with pytest.raises(RuntimeError, match="número 1"):
        fill_thread(page, ["uno"])
    assert len([a for a in page.kinds("pause")]) == 10


# ── diagnóstico ──────────────────────────────────────────────────────

def test_diagnose_reports_url_testids_and_saves_a_screenshot():
    page = FakePage(url="https://x.com/compose/post")
    _, out = captured(x_browser.diagnose, page, "debug.png")
    assert "https://x.com/compose/post" in out and "SearchBox_Search_Input" in out
    assert page.kinds("screenshot") == [("screenshot", "debug.png")]


def test_diagnose_never_raises_even_if_the_page_fails():
    class Broken:
        url = "x"

        def title(self):
            raise RuntimeError("página cerrada")

    _, out = captured(x_browser.diagnose, Broken())
    assert "no se pudo diagnosticar" in out


# ── flujo completo ───────────────────────────────────────────────────

def test_a_tweet_over_280_chars_is_rejected_before_opening_the_browser():
    opened = []

    @contextmanager
    def launch():
        opened.append(True)
        yield FakePage()

    assert publish_thread_x_browser("1/2 " + "x" * 300 + "\n2/2 fin?", launch=launch, ask=answers("s")) is False
    assert opened == []


def test_an_empty_thread_is_rejected():
    assert publish_thread_x_browser("   ", launch=launcher(FakePage()), ask=answers("s")) is False


def test_without_a_session_it_waits_for_you_to_log_in_and_then_continues():
    page = FakePage(logged_in=False)
    replies = iter(["", "s"])

    def ask(prompt=""):
        page.logged_in = True
        return next(replies)

    assert publish_thread_x_browser(THREAD, launch=launcher(page), ask=ask) is True
    assert len(page.kinds("type")) == 3


def test_it_gives_up_with_a_diagnosis_if_the_compose_box_never_appears():
    page = FakePage(logged_in=False)
    ok, out = captured(publish_thread_x_browser, THREAD, launch=launcher(page), ask=answers(""))
    assert ok is False and page.kinds("type") == []
    assert "data-testid" in out and page.kinds("screenshot")


def test_a_failure_while_writing_prints_a_diagnosis_and_still_raises():
    page = FakePage()
    page.box_count = 0
    with pytest.raises(RuntimeError):
        captured(publish_thread_x_browser, THREAD, launch=launcher(page), ask=answers("s"))
    assert page.kinds("screenshot")


def test_a_page_already_on_the_compose_screen_is_not_navigated_again():
    page = FakePage(url="https://x.com/compose/post")
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=answers("n"))
    assert page.kinds("goto") == []


def test_an_interrupted_navigation_is_retried_instead_of_crashing():
    page = FakePage(goto_failures=1)
    ok = publish_thread_x_browser(THREAD, launch=launcher(page), ask=answers("s"))
    assert ok is True and len(page.kinds("goto")) == 2


def test_other_navigation_errors_are_not_swallowed():
    page = FakePage()

    def boom(url, wait_until="load"):
        raise RuntimeError("net::ERR_INTERNET_DISCONNECTED")

    page.goto = boom
    with pytest.raises(RuntimeError):
        publish_thread_x_browser(THREAD, launch=launcher(page), ask=answers("s"))


# ── confirmar y publicar ─────────────────────────────────────────────

def test_s_presses_post_after_the_thread_is_written_and_returns_true():
    page = FakePage()
    assert publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, "s")) is True
    assert len(post_clicks(page)) == 1
    assert [a[1] for a in page.kinds("type")] == ["1/3 primero", "2/3 segundo", "3/3 ¿tercero?"]


def test_post_is_pressed_only_after_the_confirmation_never_before():
    page = FakePage()
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, "s"))
    order = [a[0] if a[0] == "ask" else "post" for a in page.actions
             if a[0] == "ask" or (a[0] == "click" and a[1] == POST_CLICK)]
    assert order == ["ask", "post"]


def test_the_composer_is_checked_inside_the_dialog_so_the_home_composer_behind_it_does_not_matter():
    page = FakePage()
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, "s"))
    assert page.kinds("wait")[-1] == ("wait", '[role="dialog"] textarea', "detached")


def test_any_other_answer_does_not_publish():
    for reply in ["n", "", "no", "x"]:
        page = FakePage()
        assert publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, reply)) is False
        assert post_clicks(page) == []


def test_p_means_you_already_posted_it_yourself_and_never_presses_post():
    page = FakePage()
    assert publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, "p")) is True
    assert post_clicks(page) == []


def test_the_answer_is_not_case_sensitive():
    page = FakePage()
    assert publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, " S ")) is True


def test_a_post_that_cannot_be_confirmed_asks_you_and_trusts_your_answer():
    page = FakePage(post_disappears=False)
    ok, out = captured(publish_thread_x_browser, THREAD, launch=launcher(page), ask=answers("s", "s"))
    assert ok is True and "No pude confirmar" in out
    page = FakePage(post_disappears=False)
    ok, _ = captured(publish_thread_x_browser, THREAD, launch=launcher(page), ask=answers("s", "n"))
    assert ok is False


def test_there_is_no_unattended_mode_any_more(monkeypatch):
    monkeypatch.setenv("X_BROWSER_SUBMIT", "1")
    page = FakePage()
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=asking(page, "n"))
    assert post_clicks(page) == []


def test_a_single_tweet_is_also_published_with_the_same_flow():
    page = FakePage()
    assert publish_thread_x_browser("un solo tweet", launch=launcher(page), ask=asking(page, "s")) is True
    assert len(post_clicks(page)) == 1 and not [a for a in page.kinds("click") if a[1].startswith("add#")]


def test_the_post_selector_matches_both_post_and_post_all():
    assert 'has-text("Post")' in x_browser.POST_BUTTON and ":not([disabled])" in x_browser.POST_BUTTON


# ── buscar el navegador ──────────────────────────────────────────────

BRAVE_WIN = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"


def test_a_valid_browser_path_in_the_env_wins():
    assert x_browser.find_browser(env={"BROWSER_PATH": "/opt/mi/brave"}, exists=lambda p: p == "/opt/mi/brave",
                                  which=lambda name: None) == "/opt/mi/brave"


def test_an_invalid_browser_path_in_the_env_is_not_replaced_silently():
    assert x_browser.find_browser(env={"BROWSER_PATH": "/no/existe"}, exists=lambda p: p == BRAVE_WIN,
                                  which=lambda name: None) is None


def test_brave_is_found_in_its_default_windows_folder():
    assert x_browser.find_browser(env={}, exists=lambda p: p == BRAVE_WIN, which=lambda name: None) == BRAVE_WIN


def test_brave_is_found_through_the_path_as_a_last_resort():
    assert x_browser.find_browser(env={}, exists=lambda p: False,
                                  which=lambda n: "/usr/local/bin/brave" if n == "brave" else None) == "/usr/local/bin/brave"


def test_none_when_there_is_no_browser():
    assert x_browser.find_browser(env={}, exists=lambda p: False, which=lambda name: None) is None


def test_the_browser_is_opened_with_a_debug_port_and_its_own_profile():
    cmd = x_browser.browser_command("brave.exe", ".browser_profile/brave", port=9333)
    assert cmd[0] == "brave.exe" and "--remote-debugging-port=9333" in cmd
    profile = next(a for a in cmd if a.startswith("--user-data-dir="))
    assert profile.endswith("brave") and ".browser_profile" in profile
    assert cmd[-1] == x_browser.COMPOSE_URL


def test_waiting_for_the_port_succeeds_after_a_few_retries():
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) < 3:
            raise OSError("todavía no")
        return 200

    ticks = iter(range(100))
    assert x_browser.wait_for_debug_port(fetch=fetch, sleep=lambda s: None, clock=lambda: next(ticks)) is True
    assert len(calls) == 3


def test_waiting_for_the_port_gives_up_after_the_timeout():
    ticks = iter(range(0, 1000, 5))

    def fetch(url):
        raise OSError("nunca")

    assert x_browser.wait_for_debug_port(timeout=20, fetch=fetch, sleep=lambda s: None,
                                         clock=lambda: next(ticks)) is False


def test_the_real_browser_is_preferred_when_it_exists(monkeypatch):
    monkeypatch.setattr(x_browser, "find_browser", lambda *a, **k: "brave.exe")
    assert x_browser._default_launch() is x_browser._launch_real_browser
    monkeypatch.setattr(x_browser, "find_browser", lambda *a, **k: None)
    assert x_browser._default_launch() is x_browser._launch_context


# ── cerrar el navegador ──────────────────────────────────────────────

class FakeCdpSession:
    def __init__(self, log, fails):
        self.log, self.fails = log, fails

    def send(self, command):
        self.log.append(("send", command))
        if self.fails:
            raise RuntimeError("Target closed")


class FakeBrowser:
    def __init__(self, fails=False, pages=None):
        self.log, self.fails = [], fails
        self.contexts = [FakeContext(self, pages or [])]

    def new_browser_cdp_session(self):
        return FakeCdpSession(self.log, self.fails)

    def new_context(self):
        return FakeContext(self, [])


class FakeContext:
    def __init__(self, browser, pages):
        self.browser, self.pages = browser, pages

    def new_page(self):
        page = FakeTab(self.browser, "about:blank")
        self.pages.append(page)
        return page


class FakeTab:
    def __init__(self, browser, url):
        self.browser, self.url, self.closed = browser, url, False

    def close(self):
        self.closed = True
        self.browser.log.append(("tab closed", self.url))


class FakeProc:
    def __init__(self, exits=True, alive=True):
        self.exits, self.alive = exits, alive
        self.terminated, self.waited = False, None

    def wait(self, timeout=None):
        self.waited = timeout
        if not self.exits:
            raise subprocess.TimeoutExpired("brave", timeout)

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.terminated = True


def test_the_browser_is_asked_to_close_itself_and_is_not_killed_if_it_does():
    browser, proc = FakeBrowser(), FakeProc(exits=True)
    x_browser.shutdown_browser(browser, proc, wait=15)
    assert browser.log == [("send", "Browser.close")]
    assert proc.waited == 15 and proc.terminated is False


def test_the_browser_is_killed_only_if_it_does_not_exit_in_time():
    proc = FakeProc(exits=False)
    x_browser.shutdown_browser(FakeBrowser(), proc, wait=1)
    assert proc.terminated is True


def test_a_closed_connection_while_closing_is_not_an_error():
    proc = FakeProc(exits=True)
    x_browser.shutdown_browser(FakeBrowser(fails=True), proc)
    assert proc.terminated is False and proc.waited is not None


def test_shutting_down_a_browser_opened_by_another_run_only_asks_it_to_close():
    browser = FakeBrowser()
    x_browser.shutdown_browser(browser, None)
    assert browser.log == [("send", "Browser.close")]


# ── que el navegador quede abierto al terminar ───────────────────────

def stub_launch_environment(monkeypatch, browser, port_open_at_start=False, port_opens_later=True, proc=None):
    """Reemplaza Popen, el puerto de depuración y Playwright por simulaciones."""
    spawned = []
    proc = proc or FakeProc()

    def fake_spawn(cmd):
        spawned.append(cmd)
        return proc

    ports = iter([port_open_at_start, port_opens_later])
    monkeypatch.setattr(x_browser, "find_browser", lambda *a, **k: "brave.exe")
    monkeypatch.setattr(x_browser, "_spawn_browser", fake_spawn)
    monkeypatch.setattr(x_browser, "wait_for_debug_port", lambda *a, **k: next(ports))
    monkeypatch.setattr(x_browser.os, "makedirs", lambda *a, **k: None)

    class FakePlaywright:
        chromium = types.SimpleNamespace(connect_over_cdp=lambda url: browser)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            browser.log.append(("playwright stopped",))

    api = types.ModuleType("playwright.sync_api")
    api.sync_playwright = lambda: FakePlaywright()
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", api)
    return spawned, proc


def test_by_default_the_browser_and_the_tab_stay_open_when_the_script_ends(monkeypatch):
    monkeypatch.delenv("X_BROWSER_CLOSE", raising=False)
    browser = FakeBrowser()
    spawned, proc = stub_launch_environment(monkeypatch, browser)
    with x_browser._launch_real_browser() as page:
        assert page.url == "about:blank"
    assert len(spawned) == 1
    assert ("send", "Browser.close") not in browser.log
    assert not any(entry[0] == "tab closed" for entry in browser.log)
    assert proc.terminated is False and proc.waited is None
    assert ("playwright stopped",) in browser.log            # solo se cortó la conexión


def test_the_browser_stays_open_even_if_the_run_fails(monkeypatch):
    monkeypatch.delenv("X_BROWSER_CLOSE", raising=False)
    browser = FakeBrowser()
    spawned, proc = stub_launch_environment(monkeypatch, browser)
    with pytest.raises(RuntimeError):
        with x_browser._launch_real_browser():
            raise RuntimeError("falló algo mientras escribía")
    assert ("send", "Browser.close") not in browser.log and proc.terminated is False


def test_with_x_browser_close_the_tab_is_closed_and_the_browser_is_asked_to_quit(monkeypatch):
    monkeypatch.setenv("X_BROWSER_CLOSE", "1")
    browser = FakeBrowser()
    spawned, proc = stub_launch_environment(monkeypatch, browser)
    with x_browser._launch_real_browser():
        pass
    assert ("send", "Browser.close") in browser.log
    assert any(entry[0] == "tab closed" for entry in browser.log)
    assert proc.waited is not None and proc.terminated is False


def test_an_already_open_browser_is_reused_instead_of_opening_another(monkeypatch):
    monkeypatch.delenv("X_BROWSER_CLOSE", raising=False)
    browser = FakeBrowser()
    spawned, proc = stub_launch_environment(monkeypatch, browser, port_open_at_start=True)
    with x_browser._launch_real_browser():
        pass
    assert spawned == []


def test_reusing_an_open_browser_with_close_on_still_asks_it_to_quit(monkeypatch):
    monkeypatch.setenv("X_BROWSER_CLOSE", "1")
    browser = FakeBrowser()
    stub_launch_environment(monkeypatch, browser, port_open_at_start=True)
    with x_browser._launch_real_browser():
        pass
    assert ("send", "Browser.close") in browser.log


def test_an_existing_x_tab_is_reused_and_other_tabs_are_left_alone(monkeypatch):
    monkeypatch.delenv("X_BROWSER_CLOSE", raising=False)
    other = FakeTab(None, "https://example.com")
    browser = FakeBrowser()
    x_tab = FakeTab(browser, "https://x.com/home")
    browser.contexts[0].pages = [other, x_tab]
    stub_launch_environment(monkeypatch, browser, port_open_at_start=True)
    with x_browser._launch_real_browser() as page:
        assert page is x_tab
    assert len(browser.contexts[0].pages) == 2 and other.closed is False


def test_a_new_tab_is_opened_only_if_there_is_no_x_tab(monkeypatch):
    monkeypatch.delenv("X_BROWSER_CLOSE", raising=False)
    browser = FakeBrowser(pages=[FakeTab(None, "https://example.com")])
    stub_launch_environment(monkeypatch, browser, port_open_at_start=True)
    with x_browser._launch_real_browser() as page:
        assert page.url == "about:blank"
    assert len(browser.contexts[0].pages) == 2


def test_if_the_debug_port_never_opens_the_spawned_browser_is_stopped_and_the_error_is_clear(monkeypatch):
    browser = FakeBrowser()
    spawned, proc = stub_launch_environment(monkeypatch, browser, port_opens_later=False)
    with pytest.raises(RuntimeError, match="puerto de depuración"):
        with x_browser._launch_real_browser():
            pass
    assert proc.terminated is True


def test_without_a_browser_installed_the_error_says_how_to_fix_it(monkeypatch):
    monkeypatch.setattr(x_browser, "find_browser", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="BROWSER_PATH"):
        with x_browser._launch_real_browser():
            pass


def test_the_session_profiles_live_in_an_ignorable_folder():
    assert x_browser.PROFILE_DIR.startswith(".browser_profile")
    assert x_browser.BRAVE_PROFILE_DIR.startswith(".browser_profile")