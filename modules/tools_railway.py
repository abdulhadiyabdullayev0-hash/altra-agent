"""Railway GraphQL yordamchilari (bot.py'dan ko'chirilgan, toza modul).

Token: ALTRA_RW_TOKEN or RAILWAY_TOKEN or RAILWAY_API_TOKEN.
"""
import os
import re
import time

import requests

RW_TOKEN = (
    os.getenv("OWNER_RW_TOKEN")
    or os.getenv("ALTRA_RW_TOKEN")
    or os.getenv("RAILWAY_TOKEN")
    or os.getenv("RAILWAY_API_TOKEN")
    or ""
)
RW_API = "https://backboard.railway.com/graphql/v2"
RW_PROJECT = os.getenv("ALTRA_RW_PROJECT", "6b48fa6f-0a6f-45b7-8f25-abf167e20b6e")
RW_ENV = os.getenv("ALTRA_RW_ENV", "9c5573f8-592c-47f6-97bf-7aaa0ce08e98")
RW_SERVICE = os.getenv("ALTRA_RW_SERVICE", "fb3af68b-1f46-472c-9409-973b56bbe4f0")

DEPLOY_OK = "SUCCESS"
DEPLOY_DONE = ("SUCCESS", "FAILED", "CRASHED", "REMOVED")


def _rw_headers():
    if RW_TOKEN.startswith("rlwy_proj_"):
        return {"Project-Access-Token": RW_TOKEN, "Content-Type": "application/json"}
    return {"Authorization": f"Bearer {RW_TOKEN}", "Content-Type": "application/json"}


def _rw(query, variables=None):
    r = requests.post(
        RW_API,
        headers=_rw_headers(),
        json={"query": query, "variables": variables or {}},
        timeout=60,
    )
    try:
        return r.json()
    except Exception:
        return {"errors": [{"message": r.text[:200]}]}


def _rw_err(j):
    errs = j.get("errors") or []
    return errs[0].get("message", "noma'lum xato") if errs else "ma'lumot yo'q"


def _dep_ids(project_id, env_id, service_id):
    pid = project_id or RW_PROJECT
    eid = env_id or RW_ENV
    sid = service_id or RW_SERVICE
    if not (eid and sid):
        return None, "env/service id kerak. rw_tree('" + pid + "') bilan ko'ring."
    return (pid, eid, sid), None


def rw_projects():
    """Railway'dagi barcha loyihalar (account token kerak)."""
    if not RW_TOKEN:
        return "Railway ulanmagan."
    j = _rw("query{projects{edges{node{id name}}}}")
    edges = (j.get("data") or {}).get("projects", {}).get("edges") or []
    if not edges:
        j = _rw("query{me{projects{edges{node{id name}}}}}")
        edges = (j.get("data") or {}).get("me", {}).get("projects", {}).get("edges") or []
    if not edges:
        return f"Loyiha topilmadi: {_rw_err(j)}"
    return "\n".join(f"{e['node']['name']} — {e['node']['id']}" for e in edges)


def rw_create_service(project_id, name, repo=None, branch=None, environment_id=None):
    """Railway loyihasida servis yaratadi va ixtiyoriy GitHub repo'ni ulaydi."""
    if not RW_TOKEN:
        return "Railway ulanmagan."
    name = (name or "").strip()
    if not name:
        return "Servis nomi kerak."
    pid = (project_id or "").strip() or RW_PROJECT
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", pid):
        j = _rw("query{projects{edges{node{id name}}}}}")
        edges = (j.get("data") or {}).get("projects", {}).get("edges") or []
        found = next((e["node"]["id"] for e in edges if e["node"]["name"] == pid), None)
        if not found:
            return f"Loyiha topilmadi: {pid}. rw_projects bilan ro'yxatni ko'ring."
        pid = found
    source = {"repo": repo} if repo else None
    if source and branch:
        source["branch"] = branch
    variables = {"input": {"projectId": pid, "name": name}}
    if source:
        variables["input"]["source"] = source
    j = _rw(
        "mutation($input: ServiceCreateInput!){serviceCreate(input:$input){id name}}",
        variables,
    )
    svc = (j.get("data") or {}).get("serviceCreate")
    if not svc:
        return f"Servis yaratilmadi: {_rw_err(j)}"
    out = f"Servis yaratildi: {svc['name']} ({svc['id']})"
    if repo:
        out += f"\nRepo ulandi: {repo}"
    eid = environment_id
    if not eid:
        jt = _rw("query($id:String!){project(id:$id){environments{edges{node{id name}}}}}", {"id": pid})
        envs = ((jt.get("data") or {}).get("project") or {}).get("environments", {}).get("edges") or []
        if envs:
            eid = next((e["node"]["id"] for e in envs if e["node"]["name"] == "production"), envs[0]["node"]["id"])
    if eid:
        out += f"\nenvironment_id: {eid}\nservice_id: {svc['id']}"
    return out


def rw_set_vars(project_id, environment_id, service_id, variables):
    """Service env o'zgaruvchilarini yozish. variables — dict."""
    if not RW_TOKEN:
        return "Railway ulanmagan."
    if not isinstance(variables, dict) or not variables:
        return "variables bo'sh."
    j = _rw(
        "mutation($in:VariableCollectionUpsertInput!){variableCollectionUpsert(input:$in)}",
        {"in": {
            "projectId": project_id,
            "environmentId": environment_id,
            "serviceId": service_id,
            "variables": variables,
        }},
    )
    if j.get("data", {}).get("variableCollectionUpsert"):
        return "O'zgaruvchilar yozildi: " + ", ".join(sorted(variables))
    return f"Yozilmadi: {_rw_err(j)}"


def env_set(name, value, project_id=None, environment_id=None, service_id=None):
    """Bitta env o'zgaruvchisini yozadi; qiymatni hech qayerga chiqarmaydi."""
    name = (name or "").strip()
    value = str(value or "").strip()
    if not name or not value:
        return "Nomi va qiymati kerak."
    ids, err = _dep_ids(project_id, environment_id, service_id)
    if err:
        return err
    pid, eid, sid = ids
    out = rw_set_vars(pid, eid, sid, {name: value})
    if out.startswith("O'zgaruvchilar yozildi"):
        return (
            f"{name}: o'rnatildi ({len(value)} belgi). "
            "Kuchga kirishi uchun deploy kerak — deploy_now yoki push."
        )
    return out


def deploy_status(project_id=None, environment_id=None, service_id=None):
    if not RW_TOKEN:
        return "Railway ulanmagan."
    ids, err = _dep_ids(project_id, environment_id, service_id)
    if err:
        return err
    pid, eid, sid = ids
    j = _rw(
        "query($s:String!,$e:String!){serviceInstance(serviceId:$s,environmentId:$e){latestDeployment{status createdAt}}}",
        {"s": sid, "e": eid},
    )
    inst = (j.get("data") or {}).get("serviceInstance") or {}
    dep = inst.get("latestDeployment") or {}
    if not dep:
        return f"Deploy topilmadi: {_rw_err(j)}"
    return f"Deploy: {dep.get('status')} · {str(dep.get('createdAt') or '')[:16]}"


def deploy_now(project_id=None, environment_id=None, service_id=None):
    if not RW_TOKEN:
        return "Railway ulanmagan."
    ids, err = _dep_ids(project_id, environment_id, service_id)
    if err:
        return err
    pid, eid, sid = ids
    j = _rw(
        "mutation($e:String!,$s:String!){serviceInstanceRedeploy(environmentId:$e,serviceId:$s)}",
        {"e": eid, "s": sid},
    )
    if j.get("data", {}).get("serviceInstanceRedeploy"):
        return "Deploy boshlandi."
    return f"Deploy xatosi: {_rw_err(j)}"


def rw_delete_service(project_id=None, environment_id=None, service_id=None, confirm=""):
    """Railway servisini o'chirish. confirm service_id ni aynan takrorlashi shart."""
    if not RW_TOKEN:
        return "Railway ulanmagan."
    ids, err = _dep_ids(project_id, environment_id, service_id)
    if err:
        return err
    pid, eid, sid = ids
    if str(confirm or "").strip() != sid:
        return f"Tasdiq kerak: confirm maydoniga aynan service_id «{sid}» yozing."
    try:
        j = _rw(
            "mutation($e:String!,$s:String!){serviceDelete(environmentId:$e,id:$s)}",
            {"e": eid, "s": sid},
        )
    except Exception as error:
        return f"Railway tarmoq xatosi: {type(error).__name__}"
    if (j.get("data") or {}).get("serviceDelete") is True:
        return f"Servis o'chirildi: {sid}"
    return f"Servis o'chirilmadi: {_rw_err(j)}"


def rw_delete_project(project_id, confirm=""):
    """Railway loyihasini o'chirish. confirm loyiha id yoki nomini aynan takrorlaydi."""
    if not RW_TOKEN:
        return "Railway ulanmagan."
    target = str(project_id or "").strip()
    if not target:
        return "project_id yoki loyiha nomi kerak."
    try:
        jp = _rw("query{projects{edges{node{id name}}}}")
    except Exception as error:
        return f"Railway tarmoq xatosi: {type(error).__name__}"
    edges = (jp.get("data") or {}).get("projects", {}).get("edges") or []
    node = next(
        (e["node"] for e in edges if e["node"]["id"] == target or e["node"]["name"] == target),
        None,
    )
    if not node:
        return f"Loyiha topilmadi: {target}. rw_projects bilan ro'yxatni ko'ring."
    pid = node["id"]
    if str(confirm or "").strip() not in (pid, target):
        return f"Tasdiq kerak: confirm maydoniga aynan «{pid}» yoki «{target}» yozing."
    try:
        j = _rw(
            "mutation($id:String!){projectDelete(id:$id)}",
            {"id": pid},
        )
    except Exception as error:
        return f"Railway tarmoq xatosi: {type(error).__name__}"
    if (j.get("data") or {}).get("projectDelete") is True:
        return f"Loyiha o'chirildi: {node['name']} ({pid})"
    return f"Loyiha o'chirilmadi: {_rw_err(j)}"


RAILWAY_TOOLS = {
    "rw_projects": rw_projects,
    "rw_create_service": rw_create_service,
    "rw_delete_service": rw_delete_service,
    "rw_delete_project": rw_delete_project,
    "rw_set_vars": rw_set_vars,
    "env_set": env_set,
    "deploy_now": deploy_now,
    "deploy_status": deploy_status,
}

RAILWAY_SCHEMAS = [
    {"type": "function", "function": {"name": "rw_projects", "description": "Railway loyihalari ro'yxati", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "rw_create_service", "description": "Railway loyihasida servis yaratish va GitHub repo ulash", "parameters": {"type": "object", "properties": {"project_id": {"type": "string"}, "name": {"type": "string"}, "repo": {"type": "string"}, "branch": {"type": "string"}, "environment_id": {"type": "string"}}, "required": ["name"]}}},
    {"type": "function", "function": {"name": "rw_delete_service", "description": "Railway servisini o'chirish. Faqat ega aniq so'raganda; confirm ga service_id aynan yoziladi.", "parameters": {"type": "object", "properties": {"project_id": {"type": "string"}, "environment_id": {"type": "string"}, "service_id": {"type": "string"}, "confirm": {"type": "string"}}, "required": ["service_id", "confirm"]}}},
    {"type": "function", "function": {"name": "rw_delete_project", "description": "Railway loyihasini o'chirish. Faqat ega loyiha nomini aniq yozib so'raganda; confirm ga nom yoki id aynan yoziladi.", "parameters": {"type": "object", "properties": {"project_id": {"type": "string", "description": "loyiha id yoki nomi"}, "confirm": {"type": "string"}}, "required": ["project_id", "confirm"]}}},
    {"type": "function", "function": {"name": "rw_set_vars", "description": "Service env o'zgaruvchilarini yozish", "parameters": {"type": "object", "properties": {"project_id": {"type": "string"}, "environment_id": {"type": "string"}, "service_id": {"type": "string"}, "variables": {"type": "object"}}, "required": ["project_id", "environment_id", "service_id", "variables"]}}},
    {"type": "function", "function": {"name": "env_set", "description": "Bitta env o'zgaruvchisini yozish", "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "value": {"type": "string"}, "project_id": {"type": "string"}, "environment_id": {"type": "string"}, "service_id": {"type": "string"}}, "required": ["name", "value"]}}},
    {"type": "function", "function": {"name": "deploy_now", "description": "Railway servisini qayta deploy qilish", "parameters": {"type": "object", "properties": {"project_id": {"type": "string"}, "environment_id": {"type": "string"}, "service_id": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "deploy_status", "description": "Oxirgi deploy holati", "parameters": {"type": "object", "properties": {"project_id": {"type": "string"}, "environment_id": {"type": "string"}, "service_id": {"type": "string"}}}}},
]
