"""Playwright orqali bir martalik brauzer sessiyasi.

Alohida jarayon sifatida ishlaydi: bot.py argumentlar JSON faylini beradi,
natija oxirgi qatorda `BROWSER_RESULT {...}` ko'rinishida qaytadi.
"""
import json
import os
import sys
import time
from urllib.parse import urlparse

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers")

_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"}


def _url_blocked(target):
    try:
        parsed = urlparse(target)
        if parsed.scheme not in ("http", "https"):
            return True
        host = (parsed.hostname or "").strip().lower()
        if not host or host in _BLOCKED_HOSTS or host.endswith(".local"):
            return True
        if host.startswith(("127.", "10.", "192.168.", "169.254.", "172.16.", "172.17.", "172.18.", "172.19.")):
            return True
        if host.startswith("172."):
            try:
                second = int(host.split(".")[1])
                if 16 <= second <= 31:
                    return True
            except (IndexError, ValueError):
                pass
        return False
    except Exception:
        return True


def emit(result):
    print("BROWSER_RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


def main():
    out = {
        "ok": False,
        "title": "",
        "url": "",
        "text": "",
        "links": [],
        "screenshots": [],
        "errors": [],
        "steps": [],
    }
    try:
        args = json.loads(open(sys.argv[1], encoding="utf-8").read())
    except Exception as error:
        out["error"] = f"Argumentlarni o'qish xatosi: {type(error).__name__}"
        emit(out)
        return
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:
        out["error"] = f"Playwright yuklanmadi: {type(error).__name__}: {str(error)[:160]}"
        emit(out)
        return

    url = str(args.get("url") or "").strip()
    actions = args.get("actions") or []
    if not isinstance(actions, list):
        actions = []
    try:
        timeout_ms = max(5000, min(int(args.get("timeout") or 45) * 1000, 90000))
        wait_ms = max(0, min(int(args.get("wait_ms") or 1500), 15000))
        max_text = max(200, min(int(args.get("max_text") or 5000), 12000))
    except (TypeError, ValueError):
        timeout_ms, wait_ms, max_text = 45000, 1500, 5000
    screenshot = bool(args.get("screenshot", True))
    full_page = bool(args.get("full_page", False))
    outdir = str(args.get("outdir") or "")

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            try:
                context = browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    ignore_https_errors=True,
                    locale="uz-UZ",
                    user_agent=(
                        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                    ),
                )
                page = context.new_page()
                is_selfcheck = url.startswith("data:text/html")
                if not is_selfcheck:
                    def _guard_route(route):
                        target = route.request.url
                        if target.startswith("data:text/html"):
                            route.abort()
                            return
                        if _url_blocked(target):
                            try:
                                route.abort()
                            except Exception:
                                pass
                            return
                        route.continue_()

                    page.route("**/*", _guard_route)
                page.set_default_timeout(min(timeout_ms, 20000))
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                if wait_ms:
                    page.wait_for_timeout(wait_ms)

                for index, act in enumerate(actions[:12]):
                    if not isinstance(act, dict):
                        continue
                    kind = str(act.get("type") or "").strip().lower()
                    selector = str(act.get("selector") or "").strip()
                    try:
                        if kind == "click":
                            page.locator(selector).first.click(timeout=min(timeout_ms, 15000))
                        elif kind == "fill":
                            page.locator(selector).first.fill(
                                str(act.get("value") or ""), timeout=min(timeout_ms, 15000)
                            )
                        elif kind == "press":
                            page.locator(selector).first.press(
                                str(act.get("key") or "Enter"), timeout=min(timeout_ms, 15000)
                            )
                        elif kind == "wait":
                            page.wait_for_timeout(max(0, min(int(act.get("ms") or 1000), 15000)))
                        elif kind == "wait_for":
                            page.locator(selector).first.wait_for(
                                state="visible", timeout=min(timeout_ms, 20000)
                            )
                        elif kind == "scroll":
                            page.evaluate(
                                "(y) => window.scrollBy(0, y)",
                                max(-5000, min(int(act.get("pixels") or 700), 5000)),
                            )
                        elif kind == "goto":
                            target = str(act.get("url") or act.get("value") or "").strip()
                            if not target:
                                raise ValueError("goto uchun url bo'sh")
                            if not is_selfcheck and _url_blocked(target):
                                raise ValueError("manzil bloklangan (faqat ochiq http/https)")
                            page.goto(target, wait_until="domcontentloaded", timeout=timeout_ms)
                        else:
                            raise ValueError(f"noma'lum action: {kind}")
                        out["steps"].append(f"{index + 1}. {kind} ok")
                    except Exception as error:
                        msg = f"{index + 1}. {kind} xato: {type(error).__name__}: {str(error)[:140]}"
                        out["steps"].append(msg)
                        out["errors"].append(msg)

                out["title"] = (page.title() or "").strip()[:300]
                out["url"] = page.url
                try:
                    body = page.inner_text("body", timeout=5000) or ""
                except Exception:
                    body = ""
                body = "\n".join(line.strip() for line in body.splitlines() if line.strip())
                out["text"] = body[:max_text]
                try:
                    links = page.eval_on_selector_all(
                        "a[href]",
                        "els => els.slice(0, 60).map(e => ({text: (e.innerText || '').trim().slice(0, 80), href: e.href}))",
                    )
                    out["links"] = links[:40]
                except Exception:
                    out["links"] = []

                if screenshot and outdir:
                    try:
                        os.makedirs(outdir, exist_ok=True)
                        shot = os.path.join(outdir, f"browser_{int(time.time() * 1000)}.png")
                        page.screenshot(path=shot, full_page=full_page)
                        out["screenshots"].append(shot)
                        try:
                            old = sorted(
                                (os.path.join(outdir, x) for x in os.listdir(outdir) if x.startswith("browser_")),
                                key=os.path.getmtime,
                            )
                            for stale in old[:-20]:
                                os.remove(stale)
                        except Exception:
                            pass
                    except Exception as error:
                        out["errors"].append(f"skrinshot xatosi: {type(error).__name__}: {str(error)[:120]}")
                out["ok"] = True
            finally:
                browser.close()
    except Exception as error:
        out["error"] = f"{type(error).__name__}: {str(error)[:300]}"
    emit(out)


if __name__ == "__main__":
    main()
