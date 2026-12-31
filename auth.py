import sqlite3
import hashlib
import hmac
import json
import os
import secrets
import time

DB_PATH = "users.db"
HISTORY_DIR = "user_histories"
SECRET_PATH = ".auth_secret"
TOKEN_TTL = 7 * 24 * 3600  # 免登录 token 有效期：7 天

if not os.path.exists(HISTORY_DIR):
    os.makedirs(HISTORY_DIR)


def get_secret():
    """签名密钥：优先取环境变量 AUTH_SECRET，否则在本地生成并持久化一份随机密钥。"""
    env = os.getenv("AUTH_SECRET", "").strip()
    if env:
        return env.encode()
    if os.path.exists(SECRET_PATH):
        with open(SECRET_PATH, "rb") as f:
            key = f.read().strip()
        if key:
            return key
    key = secrets.token_hex(32).encode()
    with open(SECRET_PATH, "wb") as f:
        f.write(key)
    return key


def get_admin_password():
    return os.getenv("ADMIN_PASSWORD", "")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # 创建表时增加 is_banned 字段
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (username TEXT PRIMARY KEY, password TEXT, is_banned INTEGER DEFAULT 0)''')
    # 兼容旧数据库：尝试添加字段
    try:
        c.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256",password.encode(),salt.encode(),400000).hex()


def register_user(username, password):
    if username == "admin":
        return False, "Reserved username"
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users VALUES (?, ?, 0)", (username, hash_password(password)))
        conn.commit()
        return True, "注册成功！"
    except sqlite3.IntegrityError:
        return False, "该用户名已存在，请换一个。"
    finally:
        conn.close()


def login_user(username, password):
    # Administrator access requires an explicit ADMIN_PASSWORD.
    if username == "admin":
        configured = get_admin_password()
        return bool(configured) and hmac.compare_digest(password.encode("utf-8"), configured.encode("utf-8")), 0

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT password, is_banned FROM users WHERE username=?", (username,))
    row = c.fetchone()
    conn.close()

    if row and hmac.compare_digest(row[0], hash_password(password, row[0].split(":")[0]) if ":" in row[0] else hashlib.sha256(password.encode()).hexdigest()):
        return True, row[1]  # 返回 (登录成功, 是否封禁)
    return False, 0


def get_all_users():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT username, is_banned FROM users")
    users = [{"username": row[0], "is_banned": row[1]} for row in c.fetchall()]
    conn.close()
    return users


def ban_user(username):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned=1 WHERE username=?", (username,))
    conn.commit()
    conn.close()


def unban_user(username):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE users SET is_banned=0 WHERE username=?", (username,))
    conn.commit()
    conn.close()


def is_user_banned(username):
    """检查用户是否被封禁（这是报错缺少的函数！）"""
    if username == "admin":
        return False
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT is_banned FROM users WHERE username=?", (username,))
    row = c.fetchone()
    conn.close()
    return row and row[0] == 1


def generate_token(username, ttl=TOKEN_TTL):
    """生成带过期时间的 HMAC 签名 token：`{过期时间戳}.{签名}`。
    旧版只是 md5(用户名+固定口令)，任何人可伪造，现已替换。"""
    exp = int(time.time()) + int(ttl)
    payload = f"{username}|{exp}"
    sig = hmac.new(get_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{exp}.{sig}"


def verify_token(username, token):
    """校验 token 的签名与有效期，任一不满足即视为无效。"""
    try:
        exp_str, sig = str(token).split(".", 1)
        exp = int(exp_str)
    except (ValueError, AttributeError):
        return False
    if exp < time.time():
        return False
    payload = f"{username}|{exp}"
    expect = hmac.new(get_secret(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return hmac.compare_digest(expect, sig)


def get_history_path(username):
    return os.path.join(HISTORY_DIR, f"{username}_history.json")


def save_history(username, history):
    with open(get_history_path(username), "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)


def load_history(username):
    path = get_history_path(username)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return []