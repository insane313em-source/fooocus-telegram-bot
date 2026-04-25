import sqlite3

DB_PATH = "fooocus_api.db"

conn = sqlite3.connect(DB_PATH)
c = conn.cursor()

# 获取 jobs 表结构
c.execute("PRAGMA table_info(jobs)")
cols = [row[1] for row in c.fetchall()]

# --------- 添加 chat_id 字段 ---------
if "chat_id" not in cols:
    print("添加字段 chat_id")
    c.execute("ALTER TABLE jobs ADD COLUMN chat_id INTEGER DEFAULT 0")

# --------- 添加 user_id 字段（如果没有）---------
if "user_id" not in cols:
    print("添加字段 user_id")
    c.execute("ALTER TABLE jobs ADD COLUMN user_id INTEGER")

# --------- 添加 image_path 字段（如果没有）---------
if "image_path" not in cols:
    print("添加字段 image_path")
    c.execute("ALTER TABLE jobs ADD COLUMN image_path TEXT")

conn.commit()
conn.close()

print("数据库升级完成！")
