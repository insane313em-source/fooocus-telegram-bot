import time
import sqlite3
import requests
from datetime import datetime, timezone

# ===================== 配置 =====================

PAYPAL_CLIENT_ID = "Aaz-9kpu20Qy0JCCRu-lEQmz_G5RSQfMRlPKq9dEHEDs2KJFfqwT0bGwHDtPFSk7jIiTYxKVA3aGMC2K"
PAYPAL_SECRET = "ECxjLTXXnHpLJuipc9MTMG3RR2zcIA7FeSGwaqxoKwZlQZLrt2X3O8gIaY--qg57253RCpzPGd2EmnC6"

PAYPAL_API = "https://api-m.paypal.com"  # 正式环境
# 沙盒用：https://api-m.sandbox.paypal.com

RECEIVER_EMAIL = "insane313em@gmail.com"

DB_PATH = "fooocus_api.db"
CHECK_INTERVAL = 30  # 每 30 秒检查一次

# 金额 → credits 映射
AMOUNT_TO_CREDITS = {
    "5.00": 50,
    "15.00": 200,
    "30.00": 500,
}

# ===================== 数据库 =====================

def get_db():
    return sqlite3.connect(DB_PATH)

def init_table():
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS paypal_orders (
            order_id TEXT PRIMARY KEY,
            payer_email TEXT,
            amount TEXT,
            credits INTEGER,
            created_at TEXT
        )
    """)
    conn.commit()
    conn.close()

def order_exists(order_id: str) -> bool:
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT 1 FROM paypal_orders WHERE order_id=?", (order_id,))
    ok = c.fetchone() is not None
    conn.close()
    return ok

def mark_order(order_id, email, amount, credits):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        INSERT INTO paypal_orders (order_id, payer_email, amount, credits, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (order_id, email, amount, credits, datetime.now().isoformat()))
    conn.commit()
    conn.close()

def add_credits_by_email(email: str, credits: int):
    conn = get_db()
    c = conn.cursor()

    # ⚠️ 这里假设你用 email = tg_users.tg_id 映射
    # 如果你是用 /redeem 邮箱绑定 tg_id，这里可以再改
    c.execute("SELECT tg_id FROM tg_users WHERE tg_id=?", (email,))
    row = c.fetchone()
    if not row:
        conn.close()
        return False

    c.execute(
        "UPDATE tg_users SET credits = credits + ? WHERE tg_id=?",
        (credits, email)
    )
    conn.commit()
    conn.close()
    return True

# ===================== PayPal =====================

def get_access_token():
    r = requests.post(
        f"{PAYPAL_API}/v1/oauth2/token",
        auth=(PAYPAL_CLIENT_ID, PAYPAL_SECRET),
        data={"grant_type": "client_credentials"},
        timeout=15,
    )
    r.raise_for_status()
    return r.json()["access_token"]

def fetch_completed_orders(token):
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    params = {
        "intent": "CAPTURE",
        "status": "COMPLETED",
        "page_size": 20,
    }

    r = requests.get(
        f"{PAYPAL_API}/v2/checkout/orders",
        headers=headers,
        params=params,
        timeout=15,
    )
    r.raise_for_status()
    return r.json().get("orders", [])

# ===================== 主循环 =====================

def main():
    print("▶ PayPal watcher started")
    init_table()

    while True:
        try:
            token = get_access_token()
            orders = fetch_completed_orders(token)

            for o in orders:
                order_id = o["id"]
                if order_exists(order_id):
                    continue

                pu = o["purchase_units"][0]
                amount = pu["amount"]["value"]
                payee = pu["payee"]["email_address"]

                if payee.lower() != RECEIVER_EMAIL.lower():
                    continue

                if amount not in AMOUNT_TO_CREDITS:
                    print("未知金额:", amount)
                    continue

                credits = AMOUNT_TO_CREDITS[amount]
                payer = o["payer"]["email_address"]

                print(f"✔ 收到付款 {amount} USD 来自 {payer}")

                ok = add_credits_by_email(payer, credits)
                if ok:
                    mark_order(order_id, payer, amount, credits)
                    print(f"➕ 已加 {credits} credits")
                else:
                    print("⚠ 找不到对应用户，跳过")

        except Exception as e:
            print("❌ PayPal watcher error:", e)

        time.sleep(CHECK_INTERVAL)

if __name__ == "__main__":
    main()
