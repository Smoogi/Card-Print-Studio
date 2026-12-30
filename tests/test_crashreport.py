import subprocess, sys, os, textwrap
from cps import crashreport as cr


def test_exception_report_and_clean_exit(tmp_path, qapp, monkeypatch):
    import time
    monkeypatch.setitem(cr._state, "last_dialog", time.time() + 1e6)       # rate limit => no queued modal dialog that would block later widget tests
    old = sys.excepthook
    try:
        assert cr.install(tmp_path, "9.9.9", lambda: "Workspace: test\n") is None
        try: raise ValueError("boom")
        except ValueError: sys.excepthook(*sys.exc_info())
        files = list((tmp_path / "crash_reports").glob("crash_*.txt"))
        assert len(files) == 1
        t = files[0].read_text("utf-8")
        assert "ValueError: boom" in t and "9.9.9" in t and "Workspace: test" in t
        cr.clean_exit()
        assert not (tmp_path / "crash_reports" / "session.lock").exists()
    finally:
        sys.excepthook = old


def test_hard_crash_is_reported_on_next_start(tmp_path):
    code = textwrap.dedent(f"""
        import sys, ctypes
        sys.path.insert(0, r"{os.getcwd()}")
        from cps import crashreport as cr
        cr.install(r"{tmp_path}", "1.0", None)
        ctypes.string_at(0)      # access violation
    """)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True)
    assert r.returncode != 0
    prev = cr.install(tmp_path, "1.0", None)
    assert prev is not None
    txt = prev.read_text("utf-8")
    assert "ABNORMALLY" in txt and "Windows fatal exception" in txt
    cr.clean_exit()
