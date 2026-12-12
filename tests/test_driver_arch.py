'''
Unit tests for the CPU-architecture / code-signing shim in modules/open_chrome.py.

undetected-chromedriver 3.5.5 has no "mac-arm64" branch in Patcher._set_platform_name(),
so on Apple Silicon it downloads an x86_64 chromedriver and Chrome never launches
("[Errno 86] Bad CPU type in executable"). The shim resolves the driver through Selenium
Manager instead, then re-signs it because UC's cdc_ patch rewrites the binary in place and
macOS Gatekeeper SIGKILLs (-9) a binary whose signature no longer matches.

No browser, no network: everything the shim touches outside the process is stubbed.

License: MIT  (https://opensource.org/license/mit)
'''

import gc
import os
import subprocess
import sys
from unittest import mock

import pytest

import undetected_chromedriver as uc
import modules.helpers as helpers
from selenium.common.exceptions import SessionNotCreatedException
from selenium.webdriver.common.selenium_manager import SeleniumManager


# ---------------------------------------------------------------------------
# modules/open_chrome.py opens a real browser at import time. Stub the four things
# that reach outside the process, import it once, then every test works on the real
# module. binary_paths raising also makes the import exercise the fallback path.
# ---------------------------------------------------------------------------
_chrome_kwargs = []


class _FakeChrome:
    def __init__(self, **kwargs):
        _chrome_kwargs.append(kwargs)

    def maximize_window(self):
        pass

    def __del__(self):
        pass


with mock.patch.object(uc, "Chrome", _FakeChrome), \
     mock.patch.object(helpers, "make_directories", lambda paths: None), \
     mock.patch.object(helpers, "get_default_temp_profile", lambda: "/tmp/not-a-real-profile"), \
     mock.patch.object(SeleniumManager, "binary_paths", side_effect=OSError("no selenium manager")):
    import modules.open_chrome as oc


def test_import_time_launch_fell_back_to_ucs_own_download():
    '''With Selenium Manager broken, the launch must still happen the old way.'''
    assert _chrome_kwargs, "modules.open_chrome never constructed a driver"
    assert "driver_executable_path" not in _chrome_kwargs[0]


def test_failed_saved_profile_launch_does_not_open_guest_retry(monkeypatch):
    calls = []
    alerts = []

    def fail_session(*args, **kwargs):
        calls.append((args, kwargs))
        raise SessionNotCreatedException("Chrome profile is in use")

    monkeypatch.setattr(oc, "safe_mode", False)
    monkeypatch.setattr(oc, "createChromeSession", fail_session)
    monkeypatch.setattr(oc.logger, "error", lambda message: None)
    monkeypatch.setattr(oc, "critical_error_log", lambda *args: None)
    monkeypatch.setattr("pyautogui.alert", lambda *args: alerts.append(args))

    with pytest.raises(SystemExit) as exc_info:
        oc._create_initial_session()

    assert exc_info.value.code == 1
    assert calls == [((), {})]
    assert "will not" in alerts[0][0]


def test_windows_invalid_handle_during_uc_cleanup_is_ignored(monkeypatch):
    '''A stale Windows process handle during UC finalization is harmless.'''
    monkeypatch.setattr(oc.sys, "platform", "win32")
    error = OSError("The handle is invalid")
    error.winerror = 6

    def raise_invalid_handle(self):
        raise error

    monkeypatch.setattr(
        oc._SafeChrome.__mro__[1],
        "__del__",
        raise_invalid_handle,
        raising=False,
    )
    driver = object.__new__(oc._SafeChrome)

    oc._SafeChrome.__del__(driver)
    monkeypatch.setattr(oc._SafeChrome, "__del__", lambda self: None)
    error.__traceback__ = None
    del driver
    gc.collect()


def test_uc_cleanup_still_raises_other_errors(monkeypatch):
    monkeypatch.setattr(oc.sys, "platform", "win32")
    error = OSError("Access is denied")
    error.winerror = 5

    def raise_access_denied(self):
        raise error

    monkeypatch.setattr(
        oc._SafeChrome.__mro__[1],
        "__del__",
        raise_access_denied,
        raising=False,
    )
    driver = object.__new__(oc._SafeChrome)

    with pytest.raises(OSError, match="Access is denied"):
        oc._SafeChrome.__del__(driver)
    monkeypatch.setattr(oc._SafeChrome, "__del__", lambda self: None)
    error.__traceback__ = None
    del driver
    gc.collect()


def test_selenium_manager_failure_returns_none(monkeypatch):
    '''Anything Selenium Manager throws means "fall back", never "crash".'''
    monkeypatch.setattr(SeleniumManager, "binary_paths", mock.Mock(side_effect=OSError("boom")))
    assert oc.get_managed_driver_path() is None


def test_selenium_manager_returning_junk_returns_none(monkeypatch):
    '''A result without driver_path is a KeyError, and that is still a fallback.'''
    monkeypatch.setattr(SeleniumManager, "binary_paths", mock.Mock(return_value={"code": 1}))
    assert oc.get_managed_driver_path() is None


def test_windows_managed_driver_path_includes_exe(monkeypatch, tmp_path):
    copied = []
    driver_cache = str(tmp_path / "uc-cache")

    class _FakePatcher:
        def __init__(self, executable_path=None):
            self.executable_path = executable_path

        def auto(self):
            assert self.executable_path.endswith("chromedriver.exe")

    _FakePatcher.data_path = driver_cache

    monkeypatch.setattr(oc.sys, "platform", "win32")
    monkeypatch.setattr(SeleniumManager, "binary_paths", mock.Mock(return_value={"driver_path": "selenium-cache-driver"}))
    monkeypatch.setattr(oc.os, "makedirs", lambda *args, **kwargs: None)
    monkeypatch.setattr(oc.shutil, "copy2", lambda source, target: copied.append((source, target)))
    monkeypatch.setattr(oc.uc, "Patcher", _FakePatcher)
    monkeypatch.setattr(oc, "_adhoc_sign", lambda path: None)

    path = oc.get_managed_driver_path()

    assert copied == [("selenium-cache-driver", os.path.join(driver_cache, "chromedriver.exe"))]
    assert path == os.path.join(driver_cache, "chromedriver.exe")


def test_chrome_major_version_is_read_from_browser_version(monkeypatch):
    monkeypatch.setattr(
        SeleniumManager,
        "binary_paths",
        mock.Mock(return_value={"browser_path": "chrome.exe"}),
    )
    monkeypatch.setattr(
        oc.subprocess,
        "run",
        mock.Mock(return_value=mock.Mock(stdout="Google Chrome 158.0.8127.108", stderr="")),
    )

    assert oc._chrome_major_version() == 158


@pytest.mark.parametrize(
    "chrome_major, expected_profile",
    [
        (135, "C:\\Chrome\\User Data"),
        (158, None),
    ],
)
def test_chrome_136_and_newer_use_a_separate_persistent_profile(
    monkeypatch, tmp_path, chrome_major, expected_profile
):
    class _FakeOptions:
        def __init__(self):
            self.arguments = []

        def add_argument(self, argument):
            self.arguments.append(argument)

    class _FakeDriver:
        def __init__(self, options, **kwargs):
            self.options = options

        def maximize_window(self):
            pass

    separate_profile = str(tmp_path / "auto-job-apply-profile")
    expected_profile = expected_profile or separate_profile
    monkeypatch.setattr(oc, "safe_mode", False)
    monkeypatch.setattr(oc, "_chrome_major_version", lambda: chrome_major)
    monkeypatch.setattr(oc, "find_default_profile_directory", lambda: "C:\\Chrome\\User Data")
    monkeypatch.setattr(oc, "get_default_temp_profile", lambda: separate_profile)
    monkeypatch.setattr(oc, "make_directories", lambda paths: None)
    monkeypatch.setattr(oc, "print_lg", lambda *args, **kwargs: None)
    monkeypatch.setattr(oc, "get_managed_driver_path", lambda: None)
    monkeypatch.setattr(oc.uc, "ChromeOptions", _FakeOptions)
    monkeypatch.setattr(oc, "_SafeChrome", _FakeDriver)
    monkeypatch.setattr(oc, "WebDriverWait", lambda driver, timeout: None)
    monkeypatch.setattr(oc, "ActionChains", lambda driver: None)

    options, driver, actions, wait = oc.createChromeSession()

    assert f"--user-data-dir={expected_profile}" in options.arguments


@pytest.mark.parametrize("platform", ["win32", "linux", "linux2"])
def test_non_darwin_never_shells_out_to_codesign(monkeypatch, platform):
    monkeypatch.setattr(sys, "platform", platform)
    run = mock.Mock()
    monkeypatch.setattr(oc.subprocess, "run", run)
    oc._adhoc_sign("/some/chromedriver")
    run.assert_not_called()


@pytest.mark.parametrize("boom", [
    FileNotFoundError("codesign"),                                  # no Xcode command line tools
    subprocess.CalledProcessError(1, "codesign"),                   # signing itself failed
])
def test_codesign_failure_is_logged_not_raised(monkeypatch, boom, log_records):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(oc.subprocess, "run", mock.Mock(side_effect=boom))
    oc._adhoc_sign("/some/chromedriver")                            # must not raise
    assert any("-9" in r.getMessage() for r in log_records), log_records


def test_patch_happens_before_signing_and_never_on_the_selenium_cache(monkeypatch, tmp_path):
    '''The whole point of the ordering: UC's patch invalidates the signature, so
    copy -> patch -> sign -> hand to uc.Chrome(). Signing first would be undone.'''
    order = []
    cached = str(tmp_path / "selenium-cache" / "chromedriver")

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(SeleniumManager, "binary_paths", mock.Mock(return_value={"driver_path": cached}))
    monkeypatch.setattr(oc.shutil, "copy2", lambda s, d: order.append(("copy", s, d)))
    monkeypatch.setattr(oc.subprocess, "run", lambda cmd, **kw: order.append(("codesign", cmd[-1])))

    class _FakePatcher:
        data_path = str(tmp_path / "app-dir")

        def __init__(self, executable_path=None, **kw):
            self.executable_path = executable_path

        def auto(self):
            order.append(("patch", self.executable_path))

    monkeypatch.setattr(oc.uc, "Patcher", _FakePatcher)

    path = oc.get_managed_driver_path()

    assert [step[0] for step in order] == ["copy", "patch", "codesign"]
    assert order[0][1] == cached and order[0][2] == path         # copied OUT of the shared cache
    assert order[1][1] == path and order[2][1] == path           # patched and signed our copy only
    assert cached not in (order[1][1], order[2][1])              # the shared cache is never patched
