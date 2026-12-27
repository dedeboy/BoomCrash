"""Startup smoke test for the Kivy phone app using a minimal Kivy stub.

Catches Python-level startup errors in app/main.py (like duplicate widget
kwargs during screen construction) without needing Kivy or a display.
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import types


class _Canvas:
    def __init__(self):
        self.ops = []
        self.before = self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def add(self, op):
        self.ops.append(op)

    def clear(self):
        self.ops.clear()

    def append(self, op):
        self.ops.append(op)


class _Inst:
    def __init__(self, *args, **kwargs):
        self.circle = kwargs.get("circle")
        self.rounded_rectangle = kwargs.get("rounded_rectangle")


class _EventDispatcher:
    def __init__(self, **kwargs):
        self._bindings = {}
        self.canvas = _Canvas()
        for key, value in kwargs.items():
            setattr(self, key, value)

    def bind(self, **kwargs):
        for key, fn in kwargs.items():
            self._bindings.setdefault(key, []).append(fn)

    def setter(self, name):
        return lambda value: setattr(self, name, value)

    def add_widget(self, widget):
        if not hasattr(self, "children"):
            self.children = []
        self.children.append(widget)
        setattr(widget, "parent", self)
        return widget

    def __getattr__(self, name):
        if name in ("x", "y", "width", "height"):
            return 0
        if name in ("pos", "center", "texture_size"):
            return (0, 0)
        if name == "size":
            return (100, 100)
        raise AttributeError(name)


class _Widget(_EventDispatcher):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.center = (50, 50)
        self.size = (100, 100)
        self.pos = (0, 0)
        self.bg = _Inst()
        self.border = _Inst()
        self.bg_ring = _Inst()
        self.fg_ring = _Inst()
        self.fg_color = _Inst()


class _App(_EventDispatcher):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.user_data_dir = tempfile.mkdtemp(prefix="bc_kivy_startup_")


class _Window:
    clearcolor = (0, 0, 0, 1)


class _Clock:
    @staticmethod
    def schedule_interval(fn, seconds):
        return 0

    @staticmethod
    def schedule_once(fn, seconds=0, *args):
        fn(0)
        return 0


class _Screen(_EventDispatcher):
    def __init__(self, name="", **kwargs):
        super().__init__(**kwargs)
        self.name = name


def _install_kivy_stub():
    modules = {}

    def make(name, **attrs):
        mod = types.ModuleType(name)
        for key, value in attrs.items():
            setattr(mod, key, value)
        modules[name] = mod
        return mod

    make("kivy")
    make("kivy.app", App=_App)
    make("kivy.clock", Clock=_Clock)
    make("kivy.core")
    make("kivy.core.window", Window=_Window)
    make("kivy.graphics", Color=_Inst, Line=_Inst, Rectangle=_Inst, RoundedRectangle=_Inst)
    make("kivy.metrics", dp=lambda value: value)
    make("kivy.uix")
    for modname, clsname, base in (
        ("kivy.uix.boxlayout", "BoxLayout", _EventDispatcher),
        ("kivy.uix.button", "Button", _EventDispatcher),
        ("kivy.uix.floatlayout", "FloatLayout", _EventDispatcher),
        ("kivy.uix.gridlayout", "GridLayout", _EventDispatcher),
        ("kivy.uix.label", "Label", _EventDispatcher),
        ("kivy.uix.scrollview", "ScrollView", _EventDispatcher),
        ("kivy.uix.spinner", "Spinner", _EventDispatcher),
        ("kivy.uix.textinput", "TextInput", _EventDispatcher),
    ):
        make(modname, **{clsname: type(clsname, (base,), {})})
    make("kivy.uix.screenmanager", Screen=_Screen,
         ScreenManager=type("ScreenManager", (_EventDispatcher,), {}),
         SlideTransition=type("SlideTransition", (object,), {}))
    make("kivy.uix.widget", Widget=_Widget)
    return modules


def test_builds_and_refreshes():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    app_path = os.path.join(root, "app", "main.py")
    saved_modules = {k: v for k, v in sys.modules.items() if k == "kivy" or k.startswith("kivy.")}
    saved_path = list(sys.path)
    stub_modules = _install_kivy_stub()
    data_dir = None
    try:
        sys.modules.update(stub_modules)
        sys.path.insert(0, root)
        sys.path.insert(0, os.path.join(root, "app"))
        spec = importlib.util.spec_from_file_location("bc_kivy_app_main", app_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        app = module.BoomCrashApp()
        built = app.build()
        assert len(built.children) >= 2
        app.refresh()
        app.apply_symbol_labels()
        app.update_memory_labels()
        app.show_screen("tape")
        app.show_screen("backtest")
        app.show_screen("setup")
        app.stop_agent()
        app.clear_learned()
        app.setup.save()
        data_dir = getattr(app, "data_dir", None)
    finally:
        for key in [k for k in list(sys.modules) if k == "kivy" or k.startswith("kivy.")]:
            del sys.modules[key]
        sys.modules.update(saved_modules)
        sys.modules.pop("bc_kivy_app_main", None)
        sys.path[:] = saved_path
        if data_dir and os.path.isdir(data_dir):
            shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    test_builds_and_refreshes()
    print("kivy startup smoke: all assertions passed")
