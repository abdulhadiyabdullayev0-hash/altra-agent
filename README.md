# ALTRA — mustaqil shaxsiy agent

Faqat `OWNER_ID` egasi uchun ishlaydigan bitta servisli Telegram agent.
Ko'p foydalanuvchi, obuna yoki balans yo'q.

## Doimiy workspace (`/data`)

Railway Volume `/data` ga ulanadi (`RAILWAY_VOLUME_MOUNT_PATH`). Kod `DATA_DIR`
(muhit: `DATA_DIR`, aks holda `/data`, aks holda joriy papka) dan foydalanadi:

- `/data/state.json` — `active_task`, `last_good_sha`, xotira (`memory`), instance holati.
- `/data/.secrets/.env` — maxfiy kalitlar (chmod 600); git'ga tushmaydi.
- `/data/agent.db` — SQLite (`DB_PATH`).
- `/data/memory/` — fayl xotirasi (`MEM_DIR`).

## Qoidalar

- Bitta `BOT_TOKEN` = bitta servis. Startupda dublikat token tekshiriladi, volume lock
  olinadi; 409 Conflict bo'lsa polling to'xtatilib, sabab egaga xabar qilinadi.
- Har bir tool sxemasi API'ga yuborishdan oldin validatordan o'tadi
  (`type == "function"`, `function.name`, `parameters.type == "object"`).
- Status UI: qadam, modul, taymer va aniq xato; yakuniy javob yuborilgach status
  xabari chatdan o'chiriladi.
- Token ulash: ega GitHub (`ghp_…` / `github_pat_…`) yoki Railway (`rlwy_…`) tokenini
  chatda yuborsa, `save_token` uni tekshiradi, `/data/.secrets/.env` ga (`OWNER_GH_TOKEN` /
  `OWNER_RW_TOKEN`) saqlaydi va runtime globallarini darhol yangilaydi — deploy shart emas.
  Token qiymati javobda, statusda, `agent.db` historyda va logda chiqmaydi.

## Ishga tushirish

`Procfile`: `web: python bot.py` (`/health` endpoint `PORT` da).
