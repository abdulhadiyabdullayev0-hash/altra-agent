"""Google Gmail va Calendar asboblari (OAuth yoki Gmail app password).

Gmail:
  - OAuth: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN
  - App password: GOOGLE_EMAIL (yoki GMAIL_USER) + GOOGLE_APP_PASSWORD (yoki GMAIL_APP_PASSWORD)
Calendar:
  - Faqat OAuth (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN)
  - Ixtiyoriy GOOGLE_CALENDAR_ID (standart: primary)
"""
import base64
import email
import imaplib
import os
import re
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL_API = "https://www.googleapis.com/calendar/v3"
TASHKENT = timezone(timedelta(hours=5))

_TOKEN_CACHE = {"access": "", "expires_at": 0.0}


def _env(*names):
    for name in names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return ""


def _oauth_creds():
    return (
        _env("GOOGLE_CLIENT_ID"),
        _env("GOOGLE_CLIENT_SECRET"),
        _env("GOOGLE_REFRESH_TOKEN"),
    )


def _has_oauth():
    return all(_oauth_creds())


def _app_password_creds():
    return (
        _env("GOOGLE_EMAIL", "GMAIL_USER", "EMAIL_ADDRESS"),
        _env("GOOGLE_APP_PASSWORD", "GMAIL_APP_PASSWORD", "EMAIL_PASSWORD"),
    )


def _has_app_password():
    return all(_app_password_creds())


def _access_token():
    """OAuth access token oladi (refresh token orqali, 5 daqiqa zaxira bilan)."""
    cid, csec, refresh = _oauth_creds()
    if not (cid and csec and refresh):
        return "", "Google OAuth ulanmagan (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN)."
    now = time.time()
    if _TOKEN_CACHE["access"] and _TOKEN_CACHE["expires_at"] > now + 300:
        return _TOKEN_CACHE["access"], ""
    try:
        r = requests.post(
            TOKEN_URL,
            data={
                "client_id": cid,
                "client_secret": csec,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
    except Exception as error:
        return "", f"Google token tarmoq xatosi: {type(error).__name__}"
    if r.status_code != 200:
        detail = ""
        try:
            detail = str(r.json().get("error_description") or r.json().get("error") or "")[:150]
        except Exception:
            detail = (r.text or "")[:150]
        return "", f"Google token HTTP {r.status_code}: {detail}"
    try:
        data = r.json()
        access = data.get("access_token", "")
        expires_in = int(data.get("expires_in") or 3600)
    except Exception:
        return "", "Google token javobi noto'g'ri."
    if not access:
        return "", "Google access token bo'sh."
    _TOKEN_CACHE["access"] = access
    _TOKEN_CACHE["expires_at"] = now + expires_in
    return access, ""


def _auth_headers():
    token, err = _access_token()
    if not token:
        return None, err
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, ""


def _gmail_auth_error():
    return (
        "Gmail ulanmagan. Ega quyidagilardan birini bersin: "
        "GOOGLE_EMAIL + GOOGLE_APP_PASSWORD (Gmail app paroli) yoki "
        "GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET + GOOGLE_REFRESH_TOKEN (OAuth). "
        "secret_save yoki env_set bilan saqlash mumkin."
    )


def _google_api_error(r):
    detail = ""
    try:
        j = r.json()
        err = j.get("error") if isinstance(j, dict) else None
        if isinstance(err, dict):
            detail = err.get("message", "")
        elif err:
            detail = str(err)
        if not detail:
            detail = j.get("error_description", "") if isinstance(j, dict) else ""
    except Exception:
        detail = (r.text or "")[:200]
    return f"HTTP {r.status_code}: {str(detail)[:200]}"


# ---------------------------------------------------------------- Gmail
def gmail_list(query="", limit=10):
    try:
        limit = max(1, min(int(limit or 10), 30))
    except (TypeError, ValueError):
        limit = 10
    query = str(query or "").strip()

    if _has_oauth():
        headers, err = _auth_headers()
        if not headers:
            return err
        params = {"maxResults": limit}
        if query:
            params["q"] = query
        try:
            r = requests.get(GMAIL_API + "/messages", headers=headers, params=params, timeout=30)
        except Exception as error:
            return f"Gmail tarmoq xatosi: {type(error).__name__}"
        if r.status_code != 200:
            return "Gmail xatosi: " + _google_api_error(r)
        messages = (r.json().get("messages") or []) if isinstance(r.json(), dict) else []
        if not messages:
            return "Xat topilmadi."
        out = []
        for item in messages[:limit]:
            mid = item.get("id")
            if not mid:
                continue
            try:
                mr = requests.get(
                    f"{GMAIL_API}/messages/{mid}",
                    headers=headers,
                    params={
                        "format": "metadata",
                        "metadataHeaders": ["Subject", "From", "Date"],
                    },
                    timeout=30,
                )
            except Exception:
                continue
            if mr.status_code != 200:
                continue
            data = mr.json()
            hdrs = {}
            for h in (data.get("payload") or {}).get("headers") or []:
                hdrs[str(h.get("name", "")).lower()] = str(h.get("value", ""))
            snippet = str(data.get("snippet", ""))[:160]
            out.append(
                f"- {hdrs.get('date', '')[:30]} · {hdrs.get('from', '')[:60]} · "
                f"{hdrs.get('subject', '(mavzusiz)')[:100]} — {snippet}"
            )
        return "\n".join(out) if out else "Xat topilmadi."

    if _has_app_password():
        user, password = _app_password_creds()
        mail = None
        try:
            mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
            mail.login(user, password)
            mail.select("INBOX", readonly=True)
            ids = []
            if query:
                safe = query.replace('"', " ").replace("\\", " ")[:120]
                try:
                    typ, data = mail.search(None, 'TEXT', f'"{safe}"')
                    if typ == "OK" and data and data[0]:
                        ids = data[0].split()
                except Exception:
                    ids = []
            if not ids:
                typ, data = mail.search(None, "ALL")
                ids = data[0].split() if typ == "OK" and data and data[0] else []
            if not ids:
                return "Xat topilmadi."
            out = []
            for mid in ids[-limit:][::-1]:
                typ, msg_data = mail.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if typ != "OK" or not msg_data:
                    continue
                raw = b""
                for part in msg_data:
                    if isinstance(part, tuple) and part[1]:
                        raw += part[1]
                msg = email.message_from_bytes(raw)
                out.append(
                    f"- {str(msg.get('Date', ''))[:30]} · {str(msg.get('From', ''))[:60]} · "
                    f"{str(msg.get('Subject', '(mavzusiz)'))[:100]}"
                )
            return "\n".join(x for x in out if x.strip("- ")) or "Xat topilmadi."
        except imaplib.IMAP4.error:
            return "Gmail IMAP login xatosi: email yoki app parol noto'g'ri."
        except Exception as error:
            return f"Gmail IMAP xatosi: {type(error).__name__}"
        finally:
            if mail is not None:
                try:
                    mail.logout()
                except Exception:
                    pass

    return _gmail_auth_error()


def gmail_send(to, subject, body):
    to = str(to or "").strip()
    subject = str(subject or "").strip()
    body = str(body or "").strip()
    if not to or not subject or not body:
        return "to, subject va body kerak."
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", to):
        return "Email manzili noto'g'ri."
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    sender = _env("GOOGLE_EMAIL", "GMAIL_USER", "EMAIL_ADDRESS")
    if sender:
        msg["From"] = sender
    msg.set_content(body)

    if _has_oauth():
        headers, err = _auth_headers()
        if not headers:
            return err
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        try:
            r = requests.post(
                GMAIL_API + "/messages/send",
                headers=headers,
                json={"raw": raw},
                timeout=30,
            )
        except Exception as error:
            return f"Gmail tarmoq xatosi: {type(error).__name__}"
        if r.status_code == 200:
            return f"Email yuborildi: {to}"
        return "Gmail yuborish xatosi: " + _google_api_error(r)

    if _has_app_password():
        user, password = _app_password_creds()
        if not sender:
            msg["From"] = user
        try:
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25) as smtp:
                smtp.login(user, password)
                smtp.send_message(msg)
            return f"Email yuborildi: {to}"
        except smtplib.SMTPAuthenticationError:
            return "Gmail SMTP login xatosi: email yoki app parol noto'g'ri."
        except Exception as error:
            return f"Gmail SMTP xatosi: {type(error).__name__}"

    return _gmail_auth_error()


# ---------------------------------------------------------------- Calendar
def _calendar_error():
    return (
        "Google Kalendar ulanmagan: OAuth kerak. Ega GOOGLE_CLIENT_ID, "
        "GOOGLE_CLIENT_SECRET va GOOGLE_REFRESH_TOKEN ni secret_save yoki env_set bilan bersin."
    )


def _parse_dt(value, default_hour=9):
    text = str(value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text = f"{text}T{default_hour:02d}:00:00+05:00"
    elif text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TASHKENT)
    return dt


def calendar_list(days=7, limit=20):
    if not _has_oauth():
        return _calendar_error()
    headers, err = _auth_headers()
    if not headers:
        return err
    try:
        days = max(1, min(int(days or 7), 90))
    except (TypeError, ValueError):
        days = 7
    try:
        limit = max(1, min(int(limit or 20), 50))
    except (TypeError, ValueError):
        limit = 20
    calendar_id = _env("GOOGLE_CALENDAR_ID") or "primary"
    now = datetime.now(timezone.utc)
    params = {
        "timeMin": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "timeMax": (now + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": limit,
    }
    try:
        r = requests.get(
            f"{CAL_API}/calendars/{calendar_id}/events",
            headers=headers,
            params=params,
            timeout=30,
        )
    except Exception as error:
        return f"Kalendar tarmoq xatosi: {type(error).__name__}"
    if r.status_code != 200:
        return "Kalendar xatosi: " + _google_api_error(r)
    items = r.json().get("items") or []
    if not items:
        return f"Keyingi {days} kunda tadbir yo'q."
    out = []
    for ev in items:
        start = (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date") or ""
        end = (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date") or ""
        loc = ev.get("location") or ""
        line = f"- {start} — {ev.get('summary', '(sarlavhasiz)')}"
        if end:
            line += f" (tugash: {end})"
        if loc:
            line += f" · {loc}"
        out.append(line)
    return "\n".join(out)


def calendar_add(title, start, end=None, description="", location=""):
    if not _has_oauth():
        return _calendar_error()
    headers, err = _auth_headers()
    if not headers:
        return err
    title = str(title or "").strip()
    if not title:
        return "Tadbir sarlavhasi kerak."
    start_dt = _parse_dt(start)
    if not start_dt:
        return "Boshlanish vaqti noto'g'ri. Masalan: 2026-12-20T15:00 yoki 2026-12-20 15:00."
    if end:
        end_dt = _parse_dt(end)
        if not end_dt:
            return "Tugash vaqti noto'g'ri."
    else:
        end_dt = start_dt + timedelta(hours=1)
    calendar_id = _env("GOOGLE_CALENDAR_ID") or "primary"
    event = {
        "summary": title,
        "start": {"dateTime": start_dt.isoformat()},
        "end": {"dateTime": end_dt.isoformat()},
    }
    if description:
        event["description"] = str(description)
    if location:
        event["location"] = str(location)
    try:
        r = requests.post(
            f"{CAL_API}/calendars/{calendar_id}/events",
            headers=headers,
            json=event,
            timeout=30,
        )
    except Exception as error:
        return f"Kalendar tarmoq xatosi: {type(error).__name__}"
    if r.status_code not in (200, 201):
        return "Kalendar xatosi: " + _google_api_error(r)
    data = r.json()
    link = data.get("htmlLink") or ""
    return f"Tadbir qo'shildi: {title} — {start_dt.isoformat()}" + (f"\n{link}" if link else "")


GOOGLE_TOOLS = {
    "gmail_list": gmail_list,
    "gmail_send": gmail_send,
    "calendar_list": calendar_list,
    "calendar_add": calendar_add,
}

GOOGLE_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "gmail_list",
            "description": "Gmail xatlarini ko'rish/qidirish (sarlavha, kimdan, sana, qisqa matn).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Gmail qidiruv so'rovi, masalan from:... yoki keyword"},
                    "limit": {"type": "integer", "description": "1-30, standart 10"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gmail_send",
            "description": "Gmail orqali email yuborish. Faqat ega aniq so'raganda ishlat.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "qabul qiluvchi email"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calendar_list",
            "description": "Google Kalendardagi kelgusi tadbirlar ro'yxati.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "necha kun oldinga, 1-90 (standart 7)"},
                    "limit": {"type": "integer", "description": "1-50 (standart 20)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calendar_add",
            "description": "Google Kalendarga yangi tadbir qo'shish. Vaqt Toshkent (UTC+5) bo'yicha.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "start": {"type": "string", "description": "ISO vaqt: 2026-12-20T15:00 yoki 2026-12-20"},
                    "end": {"type": "string", "description": "ixtiyoriy; bo'sh — 1 soatdan keyin"},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                },
                "required": ["title", "start"],
            },
        },
    },
]
