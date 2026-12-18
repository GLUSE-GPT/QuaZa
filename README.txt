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


BACKUP TẠM THỜI (CẦN DEPLOY BẢN CÓ ENDPOINT)
- Trong Render Environment, đặt BACKUP_TOKEN thành chuỗi ngẫu nhiên dài ít nhất 32 ký tự.
- Không gửi BACKUP_TOKEN cho người khác và không đặt token trong URL.
- Sau khi deploy, gọi GET /admin/backup.sqlite3 với header X-Backup-Token: <BACKUP_TOKEN>.
- Endpoint trả file getkeys-backup.sqlite3. Lưu file xuống máy ngay lập tức.
- Nếu BACKUP_TOKEN chưa cấu hình, endpoint bị khóa.
- CẢNH BÁO: Deploy trên Render Free có thể thay instance và làm mất SQLite ephemeral hiện tại trước khi endpoint mới chạy. Không có bảo đảm lấy được database cũ bằng cách này.
