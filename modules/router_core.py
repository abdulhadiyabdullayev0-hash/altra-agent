"""Sof (pure) Router funksiyalari — tashqi bog'liqliksiz, test qilish oson (Stage 1A)."""

DEV_WORDS = [
    "speakly", "loyiha", "boshla", "davom", "hop", "ha", "nega", "qil",
    "yarat", "tuzat", "qo'sh", "github", "repo", "bot.py", "deploy",
    "railway", "env", "push", "router", "token", "kalit", "ulan", "secret",
]

# Oldingi faol modul bo'lsa, qisqa xabar ham dev kontekstda qoladi.
DEV_MODULES = {"github", "railway", "dev", "code"}

MAX_MODULES = 2


def _norm(text: str) -> str:
    return (text or "").lower().strip()


def dev_request(text: str, active_module: str = "") -> bool:
    """Matn dev so'zlaridan iboratmi yoki oldingi faol modul dev bo'lsami."""
    t = _norm(text)
    if active_module and active_module in DEV_MODULES:
        return True
    return any(w in t for w in DEV_WORDS)


def route_tools(text: str, history_snippet: str = "") -> list:
    """Matnga qarab 1-2 ta modul tanlaydi. Umumiy salomga bo'sh ro'yxat."""
    t = _norm(text)
    h = _norm(history_snippet)
    both = f"{t} {h}"

    # 1) Kod / GitHub / loyiha / speakly — railway ham doim birga.
    if any(w in both for w in ("speakly", "github", "repo", "bot.py", "push", "deploy", "loyiha", "kod",
                               "railway", "service", "servis", "env", "rw_", "token", "kalit", "ulan", "secret")):
        return ["github", "railway"][:MAX_MODULES]

    # 2) Health / HTTP / endpoint tekshiruv
    if any(w in both for w in ("health", "http", "endpoint", "tekshir", "status", "sayt")):
        return ["railway", "http_request"][:MAX_MODULES]

    # 3) Maqola / arxiv / ilmiy
    if any(w in both for w in ("maqola", "arxiv", "ilmiy", "tadqiqot", "research")):
        return ["open_knowledge"][:MAX_MODULES]

    # 4) Rasm / PDF / ovoz
    if any(w in both for w in ("rasm", "pdf", "ovoz", "audio", "video", "fayl")):
        return ["media_files"][:MAX_MODULES]

    # 5) Eslatma / todo / xotira
    if any(w in both for w in ("eslat", "todo", "xotira", "remember", "vazifa")):
        return ["memory_tasks"][:MAX_MODULES]

    # 6) Umumiy salom / boshqa
    return []
