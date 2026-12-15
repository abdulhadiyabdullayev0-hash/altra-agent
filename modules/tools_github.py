"""GitHub asboblari — bot.py'dan ko'chirilgan toza modul.

Token: GH_TOKEN (env: GH_TOKEN, zaxira: ALTRA_GH_TOKEN). Repo: GH_REPO (env: ALTRA_GH_REPO).
repo_edit/repo_write ichida compile() sintaksis himoyasi va avtomatik push bor.
"""
import base64
import io
import os
import re
import zipfile

import requests

GH_TOKEN = (
    os.getenv("OWNER_GH_TOKEN")
    or os.getenv("GH_TOKEN")
    or os.getenv("ALTRA_GH_TOKEN", "")
)
GH_REPO = os.getenv("ALTRA_GH_REPO", "abdulhadiyabdullayev0-hash/altra-agent")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")


def _norm_repo(repo=None):
    r = (repo or GH_REPO or "").strip().strip("/")
    if r and "/" not in r and "/" in GH_REPO:
        r = GH_REPO.split("/", 1)[0] + "/" + r
    return r


def _gh_url(path="", repo=None):
    return f"https://api.github.com/repos/{_norm_repo(repo)}/contents/{(path or '').lstrip('/')}"


def _recent_repos(limit=10):
    if not GH_TOKEN:
        return []
    try:
        r = requests.get(
            "https://api.github.com/user/repos",
            headers=_gh_headers(),
            params={"per_page": limit, "sort": "updated", "affiliation": "owner,collaborator,organization_member"},
            timeout=20,
        )
        if r.status_code != 200:
            return []
        return [x["full_name"] for x in r.json()][:limit]
    except Exception:
        return []


def _resolve_repo_for_path(path, repo=None):
    """repo berilmagan bo'lsa, fayl qaysi repo'da borligini topadi."""
    if repo:
        return _norm_repo(repo)
    p = (path or "").strip("/")
    if not p:
        return _norm_repo()
    seen = []
    for full in [_norm_repo()] + _recent_repos():
        if not full or full in seen:
            continue
        seen.append(full)
        try:
            r = requests.get(_gh_url(p, full), headers=_gh_headers(), timeout=15)
            if r.status_code == 200:
                return full
        except Exception:
            continue
    return None


_BINARY_EXT = (
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar",
    ".whl", ".so", ".dll", ".exe", ".bin", ".pyc", ".pyo", ".class", ".jar", ".mp3",
    ".mp4", ".wav", ".ogg", ".woff", ".woff2", ".ttf", ".otf", ".db", ".sqlite", ".lock",
)


def _zip_search(full_repo, q, max_hits=20):
    """Butun repo'ni bitta zipball sifatida yuklab, barcha matn fayllaridan qidiradi."""
    try:
        r = requests.get(
            f"https://api.github.com/repos/{full_repo}/zipball/HEAD",
            headers=_gh_headers(),
            timeout=40,
            stream=True,
        )
        if r.status_code != 200:
            return []
        chunks, total = [], 0
        for chunk in r.iter_content(65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > 20_000_000:
                break
            chunks.append(chunk)
        zf = zipfile.ZipFile(io.BytesIO(b"".join(chunks)))
        hits = []
        for info in zf.infolist():
            if info.is_dir() or info.file_size > 500_000:
                continue
            name = info.filename
            rel = name.split("/", 1)[1] if "/" in name else name
            low = rel.casefold()
            if any(x in low for x in ("node_modules/", ".git/", "__pycache__/", ".venv/", "venv/", "/dist/", "/build/")):
                continue
            if low.endswith(_BINARY_EXT):
                continue
            try:
                text = zf.read(info).decode("utf-8", "ignore")
            except Exception:
                continue
            if "\x00" in text[:2000]:
                continue
            file_hits = 0
            for i, line in enumerate(text.splitlines(), 1):
                if q in line.casefold():
                    hits.append(f"{full_repo}:{rel}:{i}: {line.strip()[:200]}")
                    file_hits += 1
                    if len(hits) >= max_hits:
                        return hits
                    if file_hits >= 3:
                        break
        return hits
    except Exception:
        return []


def _gh_headers():
    return {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}


def repo_read(path, start=None, end=None, repo=None):
    """Faylni satr raqamlari bilan o'qish. start/end — 1 dan boshlanadigan satrlar."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    target = _norm_repo(repo)
    r = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    if r.status_code == 404 and not repo:
        found = _resolve_repo_for_path(path)
        if found:
            target = found
            r = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    if r.status_code == 404:
        return f"Fayl topilmadi: {path} ({target}). repo_list bilan papkani ko'ring."
    if r.status_code != 200:
        return f"GitHub xatosi: {r.status_code}"
    data = r.json()
    if isinstance(data, list):
        return "\n".join(f"{x['type']}: {x['path']}" for x in data) or "Bo'sh papka."
    if data.get("type") != "file":
        return "Bu fayl emas."
    text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
    lines = text.splitlines()
    total = len(lines)
    try:
        a = max(1, int(start or 1))
        b = min(total, int(end or total))
    except (TypeError, ValueError):
        a, b = 1, total
    chunk = "\n".join(f"{i:4d}| {lines[i-1]}" for i in range(a, b + 1))
    head = f"[{target}/{path}: {a}-{b} / jami {total} satr]\n"
    if len(chunk) > 14000:
        return head + chunk[:14000] + "\n... (qisqartirildi — start/end bilan bo'lib o'qing)"
    return head + chunk


def repo_list(path="", repo=None):
    """Repo daraxtini ko'rish — papkalar va fayllar, hajmi bilan."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    r = requests.get(
        f"https://api.github.com/repos/{repo or GH_REPO}/git/trees/HEAD?recursive=1",
        headers=_gh_headers(),
        timeout=30,
    )
    if r.status_code != 200:
        return f"GitHub xatosi: {r.status_code}"
    prefix = path.strip("/")
    items = [x for x in r.json().get("tree", []) if x["type"] == "blob"]
    if prefix:
        items = [x for x in items if x["path"].startswith(prefix + "/")]
    if not items:
        return f"Bo'sh: {path or 'repo'}"
    rows = [f"{x['path']}  ({x.get('size', 0)} B)" for x in items[:200]]
    tail = f"\n... yana {len(items)-200} ta" if len(items) > 200 else ""
    return "Repo fayllari:\n" + "\n".join(rows) + tail


def repo_search(query, repo=None):
    """Barcha repo fayllari ichidan matn qidirish (satr raqamlari bilan)."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    q = (query or "").strip().lower()
    if not q:
        return "So'rov bo'sh."
    if repo:
        targets = [_norm_repo(repo)]
    else:
        targets = [_norm_repo()]
        targets += [x for x in _recent_repos() if x not in targets][:8]
    searched = []
    for full in targets:
        searched.append(full)
        hits = _zip_search(full, q)
        if hits:
            body = "\n".join(hits)
            if len(searched) > 1:
                body += f"\n(qidirilgan repo'lar: {', '.join(searched)})"
            return body
        if repo:
            break
    return (
        f"Topilmadi: {query} (qidirilgan: {', '.join(searched)}). "
        "Agar boshqa repo bo'lsa — repo parametriga owner/name yoki repo nomini yozing; "
        "repo'lar ro'yxati: gh_repos."
    )


def repo_write(path, content, message="update", replace_all=False, repo=None):
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    target = _norm_repo(repo)
    get = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    if get.status_code == 404 and not repo:
        found = _resolve_repo_for_path(path)
        if found:
            target = found
            get = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    sha = get.json().get("sha") if get.status_code == 200 else None
    if sha and not replace_all:
        try:
            old = base64.b64decode(get.json().get("content", "")).decode("utf-8", "replace")
        except Exception:
            old = ""
        if old and len(content) < len(old) * 0.6:
            return (
                f"TO'XTATILDI: yangi fayl eskisidan ancha kichik ({len(content)} vs {len(old)} belgi) — "
                "butun faylni o'qimasdan yozayotgandek. Avval repo_read bilan to'liq faylni o'qing, "
                "keyin to'liq yangi versiyani yozing. Haqiqatan qisqartirish kerak bo'lsa — replace_all=true."
            )
    if str(path).endswith(".py"):
        try:
            compile(content, str(path), "exec")
        except SyntaxError as error:
            return (
                f"TO'XTATILDI: sintaksis xatosi {error.lineno}-qatorda — {error.msg}. "
                "Fayl o'zgartirilmadi. Xatoni tuzatib qayta yozing."
            )
    payload = {"message": message, "content": base64.b64encode(content.encode()).decode()}
    if sha:
        payload["sha"] = sha
    r = requests.put(_gh_url(path, target), headers=_gh_headers(), json=payload, timeout=60)
    if r.status_code in (200, 201):
        return f"Yozildi: {target}/{path}"
    return f"Yozilmadi: {r.status_code} {r.text[:150]}"


def repo_edit(path, old, new, repo=None):
    """Fayldagi aniq matn bo'lagini almashtirish (to'liq faylni yozmasdan)."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    path = path or ""
    if ".." in path or path.startswith("/"):
        return "Yo'l noto'g'ri."
    if not old:
        return "old matni bo'sh."
    target = _norm_repo(repo)
    get = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    if get.status_code == 404 and not repo:
        found = _resolve_repo_for_path(path)
        if found:
            target = found
            get = requests.get(_gh_url(path, target), headers=_gh_headers(), timeout=30)
    if get.status_code != 200:
        return f"Fayl topilmadi: {path} ({target}, {get.status_code})"
    data = get.json()
    try:
        text = base64.b64decode(data["content"]).decode("utf-8", "replace")
    except Exception as error:
        return f"Faylni o'qish xatosi: {type(error).__name__}"
    n = text.count(old)
    if n == 0:
        return "Bu matn faylda topilmadi — old qismini aynan ko'chirib yozing."
    if n > 1:
        return f"Bu matn faylda {n} marta uchraydi — atrofiga qo'shimcha satr qo'shib, faqat bittasiga xos qiling."
    updated = text.replace(old, new, 1)
    if str(path).endswith(".py"):
        try:
            compile(updated, str(path), "exec")
        except SyntaxError as error:
            return (
                f"TO'XTATILDI: natijada sintaksis xatosi {error.lineno}-qatorda — {error.msg}. "
                "Fayl o'zgartirilmadi. Parchani tuzatib qayta yuboring."
            )
    payload = {
        "message": f"altra: edit {path}",
        "content": base64.b64encode(updated.encode()).decode(),
        "sha": data["sha"],
    }
    r = requests.put(_gh_url(path, target), headers=_gh_headers(), json=payload, timeout=60)
    if r.status_code in (200, 201):
        sha = r.json().get("commit", {}).get("sha", "")
        return f"O'zgartirildi: {target}/{path} (1 joy). Commit: {sha[:7]}. Push deploy qiladi."
    return f"Yozilmadi: {r.status_code} {r.text[:150]}"


def py_check(path, repo=None):
    """Repo'dagi Python faylni sintaksisga tekshirish (bajarilmaydi)."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    target = _norm_repo(repo)
    r = requests.get(_gh_url(path or "", target), headers=_gh_headers(), timeout=30)
    if r.status_code == 404 and not repo:
        found = _resolve_repo_for_path(path)
        if found:
            target = found
            r = requests.get(_gh_url(path or "", target), headers=_gh_headers(), timeout=30)
    if r.status_code != 200:
        return f"Fayl topilmadi: {path} ({target}, {r.status_code})"
    try:
        text = base64.b64decode(r.json()["content"]).decode("utf-8", "replace")
    except Exception as error:
        return f"O'qish xatosi: {type(error).__name__}"
    try:
        compile(text, path or "file", "exec")
        return f"Sintaksis toza: {path} ({len(text.splitlines())} satr)."
    except SyntaxError as error:
        return f"Sintaksis xatosi: qator {error.lineno}: {error.msg} | {str(error.text or '').strip()[:120]}"


def gh_repos():
    """Ega hisobidagi barcha repo'lar ro'yxati."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    r = requests.get(
        "https://api.github.com/user/repos",
        headers=_gh_headers(),
        params={"per_page": 100, "sort": "updated", "affiliation": "owner,collaborator,organization_member"},
        timeout=30,
    )
    if r.status_code != 200:
        return f"GitHub xatosi: {r.status_code} {r.text[:150]}"
    items = r.json()
    if not items:
        return "Repo yo'q."
    return "\n".join(
        f"{x['full_name']} ({'private' if x['private'] else 'public'}, {x.get('updated_at','')[:10]})"
        for x in items
    )


def gh_create(name, private=True, description=""):
    """Yangi GitHub repo yaratish."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    r = requests.post(
        "https://api.github.com/user/repos",
        headers=_gh_headers(),
        json={"name": name, "private": bool(private), "description": description, "auto_init": True},
        timeout=30,
    )
    if r.status_code == 201:
        return f"Yaratildi: {r.json()['full_name']}"
    return f"Yaratilmadi: {r.status_code} {r.text[:200]}"


def publish_site(name, html, description=""):
    """Statik sayt: GitHub repo yaratadi, index.html yozadi va Pages'ni yoqadi."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    name = re.sub(r"[^a-z0-9-]+", "-", (name or "").lower()).strip("-")[:50]
    if not name:
        return "Sayt nomi kerak (lotin harflar bilan)."
    html = (html or "").strip()
    if not html:
        return "HTML bo'sh."
    r = requests.post(
        "https://api.github.com/user/repos",
        headers=_gh_headers(),
        json={
            "name": name,
            "private": False,
            "description": description or "",
            "auto_init": True,
        },
        timeout=30,
    )
    if r.status_code == 201:
        target = r.json()["full_name"]
        branch = r.json().get("default_branch") or "main"
    elif r.status_code == 422:
        me = requests.get(
            "https://api.github.com/user", headers=_gh_headers(), timeout=30
        ).json()
        target = f"{me.get('login')}/{name}"
        info = requests.get(
            f"https://api.github.com/repos/{target}", headers=_gh_headers(), timeout=30
        )
        if info.status_code != 200:
            return f"Repo topilmadi: {target}"
        branch = info.json().get("default_branch") or "main"
    else:
        return f"Repo yaratilmadi: {r.status_code} {r.text[:200]}"

    w = repo_write("index.html", html, "sayt: index", repo=target)
    if w.startswith("TO'XTATILDI") or w.startswith("Yozilmadi"):
        return w

    p = requests.post(
        f"https://api.github.com/repos/{target}/pages",
        headers=_gh_headers(),
        json={"source": {"branch": branch, "path": "/"}},
        timeout=30,
    )
    if p.status_code not in (201, 204, 409):
        return (
            f"Fayl yozildi, lekin Pages yoqilmadi: {p.status_code} {p.text[:150]}. "
            "GitHub'da Settings → Pages → main branch ni qo'lda tanlash kerak."
        )
    owner = target.split("/")[0]
    return (
        f"Sayt tayyor: https://{owner}.github.io/{name}/ — Pages birinchi marta "
        "1-2 daqiqada ko'tariladi. Maxsus domen kerak bo'lsa cf_dns_set bilan CNAME ber."
    )


def set_menu_button(url, text="Ochish"):
    """O'z botining menyu tugmasini mini-ilova havolasiga bog'laydi."""
    if not BOT_TOKEN:
        return "Bot tokeni yo'q."
    url = (url or "").strip()
    if not url.startswith("https://"):
        return "Mini ilova HTTPS havola bo'lishi kerak."
    r = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/setChatMenuButton",
        json={
            "menu_button": {
                "type": "web_app",
                "text": (text or "Ochish")[:30],
                "web_app": {"url": url},
            }
        },
        timeout=20,
    )
    try:
        data = r.json()
    except Exception:
        data = {}
    if data.get("ok"):
        return f"Menyu tugmasi qo'yildi: «{(text or 'Ochish')[:30]}» → {url}"
    return f"Qo'yilmadi: {data.get('description') or r.status_code}"


def gh_delete(repo, confirm=""):
    """GitHub repo'ni butunlay o'chirish. confirm repo nomini aynan takrorlashi shart."""
    if not GH_TOKEN:
        return "GitHub ulanmagan."
    repo = str(repo or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        return "Repo formati: owner/name."
    if str(confirm or "").strip() != repo:
        return f"Tasdiq kerak: confirm maydoniga aynan «{repo}» yozing."
    try:
        r = requests.delete(
            f"https://api.github.com/repos/{repo}",
            headers=_gh_headers(),
            timeout=30,
        )
    except Exception as error:
        return f"GitHub tarmoq xatosi: {type(error).__name__}"
    if r.status_code == 204:
        return f"O'chirildi: {repo}"
    if r.status_code == 403:
        return f"GitHub o'chirishga ruxsat bermadi (token delete_repo scope talab qiladi): {r.text[:150]}"
    return f"O'chirilmadi: {r.status_code} {r.text[:180]}"


GITHUB_TOOLS = {
    "repo_list": repo_list,
    "repo_search": repo_search,
    "repo_read": repo_read,
    "repo_write": repo_write,
    "repo_edit": repo_edit,
    "py_check": py_check,
    "gh_repos": gh_repos,
    "gh_create": gh_create,
    "gh_delete": gh_delete,
    "publish_site": publish_site,
    "set_menu_button": set_menu_button,
}

GITHUB_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "repo_read",
            "description": "O'z GitHub repo'dan faylni satr raqamlari bilan o'qish yoki papka ro'yxatini ko'rish. Katta fayl uchun start/end bilan bo'lib o'qing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start": {"type": "integer", "description": "boshlanish satri (1 dan)"},
                    "end": {"type": "integer", "description": "oxirgi satr"},
                    "repo": {"type": "string", "description": "owner/name; bo'sh — o'z repo"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "repo_list",
            "description": "Repo'dagi barcha fayllarni ro'yxat bilan ko'rish. Kod izlashda birinchi qadam.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "papka, bo'sh — butun repo"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "repo_search",
            "description": "Repo ichidan matn/kod bo'yicha qidirish (funksiya nomi, xato matni, kalit so'z).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "repo": {"type": "string", "description": "owner/name; bo'sh — o'z repo"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "repo_write",
            "description": "O'z repo'ga fayl yozish yoki yangilash (faqat altra-agent). Push avtomatik deploy qiladi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string", "description": "faylning TO'LIQ yangi mazmuni"},
                    "message": {"type": "string"},
                    "replace_all": {"type": "boolean", "description": "ataylab qisqartirayotganda true"},
                    "repo": {"type": "string", "description": "owner/name; bo'sh — o'z repo"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "repo_edit",
            "description": "Fayldagi aniq matn bo'lagini almashtirish — katta faylni to'liq qayta yozmasdan o'zgartirish. old matni faylda aynan bir marta uchragan bo'lishi kerak.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old": {"type": "string", "description": "aynan mavjud matn"},
                    "new": {"type": "string", "description": "yangi matn"},
                    "repo": {"type": "string"},
                },
                "required": ["path", "old", "new"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "py_check",
            "description": "Repo'dagi Python faylni sintaksisga tekshirish — deploydan oldin xatoni topish uchun (kod bajarilmaydi).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "repo": {"type": "string"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gh_repos",
            "description": "Ega GitHub hisobidagi barcha repo'lar ro'yxati (boshqa loyihalarni topish uchun).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gh_create",
            "description": "Yangi GitHub repo yaratish.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "private": {"type": "boolean"},
                    "description": {"type": "string"},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gh_delete",
            "description": (
                "GitHub repo'ni butunlay o'chirish. Faqat ega repo nomini aniq yozib so'raganda "
                "ishlat; confirm maydoniga aynan owner/name yoziladi."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "repo": {"type": "string", "description": "owner/name"},
                    "confirm": {"type": "string", "description": "repo nomini aynan takrorlang"},
                },
                "required": ["repo", "confirm"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "publish_site",
            "description": (
                "Statik saytni noldan chiqarish: repo yaratadi, index.html yozadi, "
                "GitHub Pages'ni yoqadi va tayyor havolani qaytaradi. HTML'ni o'zing yozasan."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "sayt/repo nomi, lotin"},
                    "html": {"type": "string", "description": "to'liq index.html"},
                    "description": {"type": "string"},
                },
                "required": ["name", "html"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_menu_button",
            "description": (
                "O'z botining menyu tugmasini mini-ilova havolasiga bog'lash "
                "(Telegram WebApp)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "https havola"},
                    "text": {"type": "string", "description": "tugma yozuvi"},
                },
                "required": ["url"],
            },
        },
    },
]
