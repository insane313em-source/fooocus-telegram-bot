import sqlite3
from datetime import datetime, date

DB_PATH = "fooocus_api.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 用户表：每个 API Token 一条记录
    c.execute("""
    CREATE TABLE IF NOT EXISTS api_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        api_key TEXT NOT NULL UNIQUE,
        daily_limit INTEGER NOT NULL DEFAULT 50,
        used_today INTEGER NOT NULL DEFAULT 0,
        last_reset DATE
    )
    """)

    # 任务队列表
    c.execute("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        prompt TEXT NOT NULL,
        negative_prompt TEXT,
        steps INTEGER,
        width INTEGER,
        height INTEGER,
        seed INTEGER,
        status TEXT NOT NULL,   -- pending / running / done / error
        image_path TEXT,
        error_message TEXT,
        created_at DATETIME NOT NULL,
        updated_at DATETIME NOT NULL,
        FOREIGN KEY (user_id) REFERENCES api_users(id)
    )
    """)

    conn.commit()
    conn.close()
    print("Database initialized:", DB_PATH)


def create_test_user():
    """创建一个测试用用户，方便你本地调试，用固定的 api_key。"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    api_key = "TEST_API_KEY_123"  # ✨ 等下用它来调用 /generate
    name = "test_user"
    daily_limit = 30

    c.execute("SELECT id FROM api_users WHERE api_key = ?", (api_key,))
    row = c.fetchone()
    if row:
        print("Test user already exists with api_key:", api_key)
    else:
        c.execute("""
        INSERT INTO api_users (name, api_key, daily_limit, used_today, last_reset)
        VALUES (?, ?, ?, ?, ?)
        """, (name, api_key, daily_limit, 0, date.today().isoformat()))
        conn.commit()
        print("Test user created. api_key:", api_key)

    conn.close()


if __name__ == "__main__":
    init_db()
    create_test_user()