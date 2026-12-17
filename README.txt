QUAZA AI V9 PREMIUM - GET KEY SERVER (GIAI DOAN 1)

1. Deploy Render
- Tao Web Service tu repository chua thu muc getkey-server.
- Root Directory: getkey-server
- Build: pip install -r requirements.txt
- Start: uvicorn main:app --host 0.0.0.0 --port $PORT
- Tao Persistent Disk mount tai /var/data (1 GB).
- Environment:
  GETKEY_SECRET: chuoi ngau nhien dai >= 32 bytes (Render generateValue=true co the tu tao)
  KEY_REWARD_POINTS: 10
  DB_PATH: /var/data/getkeys.sqlite3
  PUBLIC_BASE_URL: https://TEN-SERVICE.onrender.com
- Health check: /health

2. API
POST /api/session (X-GetKey-Secret): {"user_id": 123, "device_id": "optional"}
POST /api/claim: {"token": "...", "device_id": "browser-random-id"}
POST /api/redeem (X-GetKey-Secret): {"user_id":123,"key":"QUAZA-XXXXXXXX"}
POST /api/confirm (X-GetKey-Secret): {"user_id":123,"key":"QUAZA-XXXXXXXX","redeem_id":"..."}
GET /health

3. Giao dich diem
- Redeem chi chuyen key sang pending, chua danh dau confirmed.
- Bot ghi point_ledger voi reference duy nhat serverkey:KEY:UID va cap nhat so du trong cung transaction SQLite.
- Bot goi confirm sau khi ghi diem thanh cong.
- Neu bot mat ket noi, nguoi dung retry /key cung ma: ledger chong cong trung, confirm co the retry.

4. Giai doan 1 cap key truc tiep de kiem thu. Day KHONG phai co che vuot link/chong vuot link; khong nen mo cong khai neu can kiem soat viec nhan thuong. Link4m chua duoc tich hop.

5. Thiet bi
Browser tao UUID ngau nhien va luu localStorage. Day chi la lien ket co ban, khong phai xac thuc phan cung hay fingerprint chac chan. Xoa site data, doi browser/thiet bi co the tao ID moi. Telegram ID va device ID la hai danh tinh rieng.
