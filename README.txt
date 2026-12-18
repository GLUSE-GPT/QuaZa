QUAZA GET KEY SERVER V1 - HUONG DAN NHANH

Root Directory: getkey-server
Build: pip install -r requirements.txt
Start: uvicorn main:app --host 0.0.0.0 --port $PORT
Health: /health

Environment:
GETKEY_SECRET=<secret ngau nhien >=32 bytes>
KEY_REWARD_POINTS=10
DB_PATH=/var/data/getkeys.sqlite3
PUBLIC_BASE_URL=https://TEN-SERVICE.onrender.com

POST /api/session, /api/redeem, /api/confirm can header X-GetKey-Secret. Swagger hien thi header nay sau ban cap nhat.
POST /api/claim xac thuc bang session token. Session 15 phut; gioi han 5 claim/user/ngay.

Can Persistent Disk mount /var/data de giu SQLite qua restart/redeploy. Render Free khong co persistent disk phu hop production.
Khong deploy neu chua sao luu DB va chua cau hinh secret.
