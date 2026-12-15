"""F2 (Claude-Science field report): the [chat] extra (pydantic-ai) is optional, so
lib/ai_tools must IMPORT cleanly without it — the composite-generator discovery walk
imports every lib submodule, and a plain `local init` / dashboard start must not die
with ModuleNotFoundError: pydantic_ai."""
import importlib
import sys


def test_ai_tools_imports_without_chat_extra(monkeypatch):
    # Hide pydantic-ai so `import pydantic_ai` raises ImportError (None in sys.modules).
    for name in list(sys.modules):
        if name == "pydantic_ai" or name.startswith("pydantic_ai."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "pydantic_ai", None)
    monkeypatch.setitem(sys.modules, "pydantic_ai.messages", None)
    monkeypatch.delitem(sys.modules, "vivarium_workbench.lib.ai_tools", raising=False)

    mod = importlib.import_module("vivarium_workbench.lib.ai_tools")
    # Imported cleanly; the pydantic-ai symbols degrade to a harmless placeholder.
    assert mod.ApprovalRequired is mod.RunContext  # all point at the same sentinel
    assert issubclass(mod.ApprovalRequired, Exception)
