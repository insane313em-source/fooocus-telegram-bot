import sqlite3

conn = sqlite3.connect("fooocus_api.db")
c = conn.cursor()

c.execute("UPDATE api_users SET daily_limit = 100")
conn.commit()
conn.close()

print("已将每天免费次数改为 100 次！")