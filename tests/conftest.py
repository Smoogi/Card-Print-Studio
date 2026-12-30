import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("CPS_DATA_DIR", tempfile.mkdtemp(prefix="cps_test_data_"))
import pytest
from PySide6.QtWidgets import QApplication as QGuiApplication

_app = None


@pytest.fixture(scope="session")
def qapp():
    global _app
    _app = QGuiApplication.instance() or QGuiApplication([])
    return _app


@pytest.fixture()
def proj(qapp):
    from cps.project import Project
    p = Project()
    yield p
    p.close()
