QUAZA GET KEY SERVER — GOI SERVER RIENG
=======================================

DEPLOY RENDER
- Tao Web Service tu repository.
- Root Directory: QUAZA_GETKEY_SERVER
- Build: pip install -r requirements.txt
- Start: uvicorn main:app --host 0.0.0.0 --port $PORT
- Health Check: /health

ENVIRONMENT
GETKEY_SECRET: secret ngau nhien >=32 ky tu, giong het ben bot.
KEY_REWARD_POINTS: diem cho moi key (mac dinh 10).
DB_PATH: /var/data/getkeys.sqlite3.
PUBLIC_BASE_URL: URL HTTPS cua Render service.

Can Persistent Disk mount /var/data de luu SQLite ben vung.
Sao luu DB truoc moi lan cap nhat; khong xoa database.

API
GET /health
POST /api/session (HMAC, phien 15 phut theo Telegram user_id)
POST /api/claim (token rieng, toi da 5 key/user/ngay, retry tra key cu)
POST /api/redeem (HMAC, kiem tra chu so huu)
POST /api/confirm (HMAC, giao dich idempotent)

Bot va server phai dung cung GETKEY_SECRET. Deploy server truoc, sau do cap nhat bot.
Khong chia se secret trong chat, log, screenshot hoac GitHub.
\n\nLINK4M V11:\n- Dat LINK4M_API_TOKEN trong Render Environment cua Get Key Server.\n- Server tao URL dich co token phien va goi https://link4m.co/api-shorten/v2 de lay shortenedUrl.\n- Bot chi nhan link Link4m; token phien khong duoc gui truc tiep cho bot.\n- API trong tai lieu Link4m hien chi xac nhan rut gon link; chua co callback/API xac minh hoan thanh quang cao.\n