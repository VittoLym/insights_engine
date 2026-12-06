import contextlib
import io
import subprocess
from contextlib import contextmanager

import pytest

from publishers import x_browser
from publishers.x_browser import fill_thread, publish_thread_x_browser, split_thread

THREAD = "1/3 primero\n2/3 segundo\n3/3 ¿tercero?"


class FakeKeyboard:
    def __init__(self, actions):
        self.actions = actions

    def type(self, text, delay=0):
        self.actions.append(("type", text))


class FakeLocator:
    def __init__(self, page, selector, count, index=None):
        self.page, self.selector, self._count, self.index = page, selector, count, index

    def count(self):
        return self._count

    @property
    def first(self):
        return FakeLocator(self.page, self.selector, self._count, 0)

    def nth(self, i):
        return FakeLocator(self.page, self.selector, self._count, i)

    def click(self):
        label = self.selector if self.index in (None, 0) and "textbox" not in self.selector else f"{self.selector}#{self.index}"
        self.page.actions.append(("click", label))


class FakePage:
    """Registra lo que se le pide al navegador, sin abrir ninguno."""

    def __init__(self, dialog=True, logged_in=True, post_disappears=True, goto_failures=0,
                 url="about:blank", testids=True, role_boxes=0):
        self.actions = []
        self.keyboard = FakeKeyboard(self.actions)
        self.dialog, self.logged_in, self.post_disappears = dialog, logged_in, post_disappears
        self.goto_failures, self.url = goto_failures, url
        self.testids, self.role_boxes = testids, role_boxes

    def goto(self, url, wait_until="load"):
        self.actions.append(("goto", url))
        if self.goto_failures:
            self.goto_failures -= 1
            raise RuntimeError(f'Page.goto: Navigation to "{url}" is interrupted by another navigation to "{url}"')
        self.url = url

    def wait_for_timeout(self, ms):
        self.actions.append(("pause", ms))

    def locator(self, selector):
        scoped = selector.startswith(x_browser.DIALOG)
        if scoped and not self.dialog:
            return FakeLocator(self, selector, 0)
        core = selector[len(x_browser.DIALOG):] if scoped else selector
        if "tweetTextarea_" in core:
            return FakeLocator(self, selector, 1 if self.testids else 0)
        if core == x_browser.ROLE_BOX:
            return FakeLocator(self, selector, self.role_boxes)
        return FakeLocator(self, selector, 0)

    def wait_for_selector(self, selector, timeout=0, state="visible"):
        self.actions.append(("wait", selector, state))
        by_role = x_browser.ROLE_BOX in selector                 # solo si el selector incluye el plan B
        has_box = self.testids or (by_role and self.role_boxes > 0)
        if state == "visible" and (not self.logged_in or not has_box):
            raise TimeoutError("no apareció la caja de texto")
        if state == "detached" and not self.post_disappears:
            raise TimeoutError("la caja no desapareció")

    def click(self, selector):
        self.actions.append(("click", selector))

    def title(self):
        return "Compose / X"

    def eval_on_selector_all(self, selector, expression):
        return ["tweetButton", "addButton"] if self.testids else ["SideNav_AccountSwitcher_Button"]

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


# ── separar el hilo ──────────────────────────────────────────────────

def test_thread_is_split_into_its_tweets():
    assert split_thread(THREAD) == ["1/3 primero", "2/3 segundo", "3/3 ¿tercero?"]


def test_a_single_text_is_one_tweet():
    assert split_thread("solo un tweet") == ["solo un tweet"]


# ── escribir el hilo ─────────────────────────────────────────────────

def test_each_tweet_is_typed_in_its_own_box_in_order():
    page = FakePage()
    fill_thread(page, ["uno", "dos", "tres"])
    assert [a[1] for a in page.kinds("type")] == ["uno", "dos", "tres"]
    boxes = [a[1] for a in page.kinds("click") if "tweetTextarea" in a[1]]
    assert [b.split("tweetTextarea_")[1] for b in boxes] == ['0"]', '1"]', '2"]']


def test_the_add_button_is_clicked_between_tweets_only():
    page = FakePage()
    fill_thread(page, ["uno", "dos", "tres"])
    assert len([a for a in page.kinds("click") if "addButton" in a[1]]) == 2
    solo = FakePage()
    fill_thread(solo, ["uno"])
    assert not [a for a in solo.kinds("click") if "addButton" in a[1]]


def test_the_dialog_box_is_used_when_there_is_a_dialog():
    page = FakePage(dialog=True)
    fill_thread(page, ["uno"])
    assert any(a[1].startswith('[role="dialog"]') for a in page.kinds("click") if "tweetTextarea" in a[1])


def test_the_plain_box_is_used_when_there_is_no_dialog():
    page = FakePage(dialog=False)
    fill_thread(page, ["uno"])
    assert [a[1] for a in page.kinds("click") if "tweetTextarea" in a[1]] == ['[data-testid="tweetTextarea_0"]']


def test_if_the_testid_disappears_the_textboxes_are_found_by_role():
    page = FakePage(testids=False, dialog=False, role_boxes=3)
    fill_thread(page, ["uno", "dos", "tres"])
    assert [a[1] for a in page.kinds("type")] == ["uno", "dos", "tres"]
    clicks = [a[1] for a in page.kinds("click") if "textbox" in a[1]]
    assert [c.rsplit("#", 1)[1] for c in clicks] == ["0", "1", "2"]


def test_a_logged_in_session_is_detected_through_the_role_box_when_the_testid_is_gone():
    page = FakePage(testids=False, dialog=False, role_boxes=3)
    ok = publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=answers("s"))
    assert ok is True and len(page.kinds("type")) == 3


def test_a_missing_box_raises_a_clear_error_after_waiting():
    page = FakePage(testids=False, dialog=False, role_boxes=1)
    with pytest.raises(RuntimeError, match="número 2"):
        fill_thread(page, ["uno", "dos"])
    assert len(page.kinds("pause")) == 10


def test_post_is_not_clicked_unless_submit_is_on():
    page = FakePage()
    fill_thread(page, ["uno", "dos"])
    assert not [a for a in page.kinds("click") if "tweetButton" in a[1]]
    sent = FakePage()
    fill_thread(sent, ["uno", "dos"], submit=True)
    assert [a for a in sent.kinds("click") if a[1] == '[data-testid="tweetButton"]']


# ── diagnóstico ──────────────────────────────────────────────────────

def captured(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args, **kwargs)
    return result, buf.getvalue()


def test_diagnose_reports_url_testids_and_saves_a_screenshot():
    page = FakePage(url="https://x.com/home")
    _, out = captured(x_browser.diagnose, page, "debug.png")
    assert "https://x.com/home" in out and "data-testid" in out and "addButton" in out
    assert page.kinds("screenshot") == [("screenshot", "debug.png")]


def test_diagnose_never_raises_even_if_the_page_fails():
    class Broken:
        url = "x"

        def title(self):
            raise RuntimeError("página cerrada")

    _, out = captured(x_browser.diagnose, Broken())
    assert "no se pudo diagnosticar" in out


# ── flujo completo ───────────────────────────────────────────────────

def test_assisted_mode_returns_true_only_if_you_say_you_posted():
    assert publish_thread_x_browser(THREAD, submit=False, launch=launcher(FakePage()), ask=answers("s")) is True
    assert publish_thread_x_browser(THREAD, submit=False, launch=launcher(FakePage()), ask=answers("n")) is False
    assert publish_thread_x_browser(THREAD, submit=False, launch=launcher(FakePage()), ask=answers("S ")) is True


def test_assisted_mode_never_clicks_post():
    page = FakePage()
    publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=answers("s"))
    assert not [a for a in page.kinds("click") if "tweetButton" in a[1]]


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
        page.logged_in = True            # mientras el script espera, vos iniciás sesión
        return next(replies)

    assert publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=ask) is True
    assert len(page.kinds("type")) == 3


def test_it_gives_up_with_false_and_a_diagnosis_if_the_compose_box_never_appears():
    page = FakePage(logged_in=False)
    ok, out = captured(publish_thread_x_browser, THREAD, submit=False, launch=launcher(page), ask=answers(""))
    assert ok is False and page.kinds("type") == []
    assert "data-testid" in out and page.kinds("screenshot")


def test_a_failure_while_writing_prints_a_diagnosis_and_still_raises():
    page = FakePage(testids=False, dialog=False, role_boxes=1)
    with pytest.raises(RuntimeError):
        captured(publish_thread_x_browser, THREAD, submit=False, launch=launcher(page), ask=answers("s"))
    assert page.kinds("screenshot")


def test_a_page_that_is_already_on_the_compose_screen_is_not_navigated_again():
    page = FakePage(url="https://x.com/compose/post")
    publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=answers("n"))
    assert page.kinds("goto") == []


def test_an_interrupted_navigation_is_retried_instead_of_crashing():
    page = FakePage(goto_failures=1)
    ok = publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=answers("s"))
    assert ok is True and len(page.kinds("goto")) == 2 and page.kinds("pause")


def test_other_navigation_errors_are_not_swallowed():
    page = FakePage()

    def boom(url, wait_until="load"):
        raise RuntimeError("net::ERR_INTERNET_DISCONNECTED")

    page.goto = boom
    with pytest.raises(RuntimeError):
        publish_thread_x_browser(THREAD, submit=False, launch=launcher(page), ask=answers("s"))


def test_submit_mode_is_true_when_the_compose_box_disappears():
    page = FakePage(post_disappears=True)
    assert publish_thread_x_browser(THREAD, submit=True, launch=launcher(page), ask=answers()) is True


def test_submit_mode_fails_loudly_if_the_post_did_not_go_through():
    page = FakePage(post_disappears=False)
    with pytest.raises(TimeoutError):
        publish_thread_x_browser(THREAD, submit=True, launch=launcher(page), ask=answers())


def test_submit_defaults_to_off_and_is_only_enabled_by_the_env_var(monkeypatch):
    monkeypatch.delenv("X_BROWSER_SUBMIT", raising=False)
    page = FakePage()
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=answers("n"))
    assert not [a for a in page.kinds("click") if "tweetButton" in a[1]]
    monkeypatch.setenv("X_BROWSER_SUBMIT", "1")
    page = FakePage()
    publish_thread_x_browser(THREAD, launch=launcher(page), ask=answers())
    assert [a for a in page.kinds("click") if "tweetButton" in a[1]]


def test_the_session_profile_lives_in_an_ignorable_folder():
    assert x_browser.PROFILE_DIR.startswith(".browser_profile")


# ── navegador real (Brave) ───────────────────────────────────────────

BRAVE_WIN = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"


def test_a_valid_browser_path_in_the_env_wins():
    found = x_browser.find_browser(env={"BROWSER_PATH": "/opt/mi/brave"}, exists=lambda p: p == "/opt/mi/brave",
                                   which=lambda name: None)
    assert found == "/opt/mi/brave"


def test_an_invalid_browser_path_in_the_env_is_not_replaced_silently():
    assert x_browser.find_browser(env={"BROWSER_PATH": "/no/existe"}, exists=lambda p: p == BRAVE_WIN,
                                  which=lambda name: None) is None


def test_brave_is_found_in_its_default_windows_folder():
    assert x_browser.find_browser(env={}, exists=lambda p: p == BRAVE_WIN, which=lambda name: None) == BRAVE_WIN


def test_brave_is_found_in_the_per_user_windows_install():
    user = r"C:\Users\PC\AppData\Local\BraveSoftware\Brave-Browser\Application\brave.exe"
    found = x_browser.find_browser(env={"LOCALAPPDATA": r"C:\Users\PC\AppData\Local"},
                                   exists=lambda p: p.replace("/", "\\") == user, which=lambda name: None)
    assert found is not None and found.endswith("brave.exe")


def test_brave_is_found_through_the_path_as_a_last_resort():
    assert x_browser.find_browser(env={}, exists=lambda p: False,
                                  which=lambda name: "/usr/local/bin/brave" if name == "brave" else None) == "/usr/local/bin/brave"


def test_none_when_there_is_no_browser():
    assert x_browser.find_browser(env={}, exists=lambda p: False, which=lambda name: None) is None


def test_the_browser_is_opened_with_a_debug_port_and_its_own_profile():
    cmd = x_browser.browser_command("brave.exe", ".browser_profile/brave", port=9333)
    assert cmd[0] == "brave.exe" and "--remote-debugging-port=9333" in cmd
    profile = next(a for a in cmd if a.startswith("--user-data-dir="))
    assert profile.endswith("brave") and ".browser_profile" in profile       # perfil propio, no el diario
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
    assert len(calls) == 3 and calls[0].endswith("/json/version")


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


def test_the_brave_profile_is_also_in_the_ignorable_folder():
    assert x_browser.BRAVE_PROFILE_DIR.startswith(".browser_profile")


# ── cierre ordenado (para no perder la sesión) ───────────────────────

class FakeCdpSession:
    def __init__(self, log, fails):
        self.log, self.fails = log, fails

    def send(self, command):
        self.log.append(("send", command))
        if self.fails:
            raise RuntimeError("Target closed")


class FakeBrowser:
    def __init__(self, fails=False):
        self.log = []
        self.fails = fails

    def new_browser_cdp_session(self):
        return FakeCdpSession(self.log, self.fails)


class FakeProc:
    def __init__(self, exits=True):
        self.exits, self.terminated, self.waited = exits, False, None

    def wait(self, timeout=None):
        self.waited = timeout
        if not self.exits:
            raise subprocess.TimeoutExpired("brave", timeout)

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
    browser, proc = FakeBrowser(fails=True), FakeProc(exits=True)
    x_browser.shutdown_browser(browser, proc)
    assert proc.terminated is False and proc.waited is not None