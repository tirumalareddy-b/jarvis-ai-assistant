"""A fake PyQt6, so the interface code can be exercised (constructed and driven) without a screen.

It does not draw anything. It only proves that the Python logic around the widgets runs: no
mistyped names, no wrong attribute, every signal hooked to an existing method.
"""
import contextlib
import importlib
import sys
import types


class _Meta(type):
    def __getattr__(cls, name):                 # Qt.AlignmentFlag.AlignCenter, QFont.Weight.Bold ...
        if name.startswith("__"):
            raise AttributeError(name)
        return Stub()


class Stub(metaclass=_Meta):
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return Stub()

    def __call__(self, *args, **kwargs):
        return Stub()

    def __or__(self, other):
        return self

    def __ror__(self, other):
        return self

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())


def _pyqt_slot(*types_, **kwargs):
    return lambda func: func                     # keep the real method


def _module(name):
    module = types.ModuleType(name)
    module.__getattr__ = lambda attr: (_pyqt_slot if attr == "pyqtSlot" else
                                       Stub if not attr.startswith("__") else
                                       (_ for _ in ()).throw(AttributeError(attr)))
    return module


@contextlib.contextmanager
def fake_pyqt6(*module_names):
    """Install the fake, import the given interface modules, and clean everything up afterwards."""
    saved = {k: v for k, v in sys.modules.items() if k.startswith(("PyQt6", "interfaces."))}
    for key in saved:
        del sys.modules[key]
    pkg = types.ModuleType("PyQt6")
    pkg.__path__ = []
    sys.modules["PyQt6"] = pkg
    for sub in ("QtCore", "QtGui", "QtWidgets"):
        mod = _module("PyQt6." + sub)
        sys.modules["PyQt6." + sub] = mod
        setattr(pkg, sub, mod)
    try:
        yield [importlib.import_module(name) for name in module_names]
    finally:
        for key in [k for k in sys.modules if k.startswith(("PyQt6", "interfaces."))]:
            del sys.modules[key]
        sys.modules.update(saved)
