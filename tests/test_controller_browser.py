from unittest import mock

import app


def test_windows_control_panel_opens_in_edge(monkeypatch, tmp_path):
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    url = "http://127.0.0.1:5000"
    popen = mock.Mock()
    open_default_browser = mock.Mock()

    monkeypatch.setattr(app.sys, "platform", "win32")
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path))
    monkeypatch.delenv("PROGRAMFILES", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(app.subprocess, "Popen", popen)
    monkeypatch.setattr(app.webbrowser, "open", open_default_browser)

    app._open_control_panel(url)

    popen.assert_called_once_with(
        [str(edge), url],
        stdin=app.subprocess.DEVNULL,
        stdout=app.subprocess.DEVNULL,
        stderr=app.subprocess.DEVNULL,
    )
    open_default_browser.assert_not_called()


def test_windows_control_panel_falls_back_when_edge_is_missing(monkeypatch):
    url = "http://127.0.0.1:5000"
    open_default_browser = mock.Mock(return_value=True)

    monkeypatch.setattr(app.sys, "platform", "win32")
    for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(app.webbrowser, "open", open_default_browser)

    app._open_control_panel(url)

    open_default_browser.assert_called_once_with(url)
