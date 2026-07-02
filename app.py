import os
import json
import sqlite3
import pandas as pd
from datetime import datetime
from flask import Flask, request, jsonify, render_template, send_from_directory, send_file, session
from werkzeug.utils import secure_filename
import io
import shutil
from pathlib import Path

app = Flask(__name__)
app.config["UPLOAD_FOLDER"] = "uploads"
app.config["DATABASE"] = "database.db"
app.config["SECRET_KEY"] = "moritech_secret_key_professional_2024"
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB max file size

# Ensure upload folders exist
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

def get_db():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        # Users Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'staff',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )"""
        )

        # Products Table (Items & Tools)
        conn.execute(
            """CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            type TEXT NOT NULL,
            stock REAL DEFAULT 0,
            unit TEXT NOT NULL,
            location TEXT,
            reorder_point REAL DEFAULT 0,
            images TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )"""
        )

        # Machines Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS machines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sn TEXT UNIQUE NOT NULL,
            model TEXT,
            name TEXT NOT NULL,
            stock INTEGER DEFAULT 1,
            location TEXT,
            parent_id INTEGER,
            images TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (parent_id) REFERENCES machines(id)
        )"""
        )

        # Transactions Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            subtype TEXT NOT NULL,
            item_id INTEGER NOT NULL,
            item_type TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit TEXT NOT NULL,
            location TEXT,
            sender TEXT,
            receiver TEXT,
            condition TEXT,
            images TEXT,
            note TEXT,
            user_id INTEGER,
            status TEXT DEFAULT 'completed',
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )"""
        )

        # Sourcing Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS sourcing (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_id INTEGER,
            item_type TEXT,
            item_name TEXT NOT NULL,
            requester TEXT NOT NULL,
            status TEXT DEFAULT 'waiting',
            note TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )"""
        )

        # Activity Logs Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT,
            action TEXT,
            target TEXT,
            target_id INTEGER,
            old_value TEXT,
            new_value TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )"""
        )

        # Settings Table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )"""
        )

        # Insert default settings
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('language', 'th')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme', 'light')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('company_name', 'Mori-Tech Machinery Co., Ltd.')")
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('currency', 'THB')")

        # Insert default admin user
        conn.execute("INSERT OR IGNORE INTO users (username, email, password, role) VALUES ('admin', 'admin@moritech.com', 'admin123', 'admin')")

        conn.commit()


init_db()

# --- Auth Routes ---
@app.route("/api/auth/signup", methods=["POST"])
def signup():
    data = request.json
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)",
                (data["username"], data["email"], data["password"], data.get("role", "staff")),
            )
            conn.commit()
        return jsonify({"success": True, "message": "User created successfully"})
    except sqlite3.IntegrityError as e:
        return jsonify({"success": False, "message": "Username or Email already exists"}), 409


@app.route("/api/auth/login", methods=["POST"])
def login():
    data = request.json
    with get_db() as conn:
        user = conn.execute(
            "SELECT * FROM users WHERE email = ? AND password = ?",
            (data["email"], data["password"]),
        ).fetchone()
        if user:
            session["user"] = dict(user)
            return jsonify({"success": True, "user": dict(user)})
    return jsonify({"success": False, "message": "Invalid email or password"}), 401


@app.route("/api/auth/me")
def auth_me():
    if "user" in session:
        return jsonify({"success": True, "user": session["user"]})
    return jsonify({"success": False, "message": "Not authenticated"}), 401


@app.route("/api/auth/logout")
def logout():
    session.pop("user", None)
    return jsonify({"success": True, "message": "Logged out successfully"})


# --- Product Routes ---
@app.route("/api/products", methods=["GET", "POST"])
def handle_products():
    if request.method == "GET":
        with get_db() as conn:
            products = conn.execute("SELECT * FROM products ORDER BY name ASC").fetchall()
            # Add image URLs to products
            products_with_images = []
            for p in products:
                p_dict = dict(p)
                if p_dict["images"]:
                    image_list = json.loads(p_dict["images"])
                    p_dict["image_urls"] = [f"/uploads/{img}" for img in image_list]
                else:
                    p_dict["image_urls"] = []
                products_with_images.append(p_dict)
            return jsonify(products_with_images)

    if request.method == "POST":
        try:
            data = request.form.to_dict()
            files = request.files.getlist("images")
            filenames = []

            # Save uploaded images
            for file in files:
                if file and file.filename:
                    filename = secure_filename(f"{datetime.now().strftime("%Y%m%d_%H%M%S")}_{file.filename}")
                    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                    filenames.append(filename)

            with get_db() as conn:
                if "id" in data and data["id"] and data["id"] != "null":
                    # Update existing product
                    old = conn.execute("SELECT * FROM products WHERE id = ?", (data["id"],)).fetchone()
                    images_json = json.dumps(filenames) if filenames else data.get("images", "[]")

                    conn.execute(
                        """UPDATE products 
                                    SET code=?, name=?, type=?, stock=?, unit=?, location=?, reorder_point=?, images=?, updated_at=CURRENT_TIMESTAMP
                                    WHERE id=?""",
                        (
                            data["code"],
                            data["name"],
                            data["type"],
                            float(data.get("stock", 0)),
                            data["unit"],
                            data["location"],
                            float(data.get("reorder_point", 0)),
                            images_json,
                            data["id"],
                        ),
                    )

                    conn.execute(
                        "INSERT INTO activity_logs (user_id, username, action, target, target_id, old_value, new_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            session.get("user", {}).get("id"),
                            session.get("user", {}).get("username", "System"),
                            "edit",
                            "product",
                            data["id"],
                            json.dumps(dict(old)),
                            json.dumps(data),
                        ),
                    )
                else:
                    # Create new product
                    conn.execute(
                        """INSERT INTO products (code, name, type, stock, unit, location, reorder_point, images)
                                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            data["code"],
                            data["name"],
                            data["type"],
                            float(data.get("stock", 0)),
                            data["unit"],
                            data["location"],
                            float(data.get("reorder_point", 0)),
                            json.dumps(filenames),
                        ),
                    )

                    conn.execute(
                        "INSERT INTO activity_logs (user_id, username, action, target, new_value) VALUES (?, ?, ?, ?, ?)",
                        (
                            session.get("user", {}).get("id"),
                            session.get("user", {}).get("username", "System"),
                            "add",
                            "product",
                            json.dumps(data),
                        ),
                    )

                conn.commit()
            return jsonify({"success": True, "message": "Product saved successfully"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/products/<int:id>", methods=["DELETE"])
def delete_product(id):
    try:
        with get_db() as conn:
            old = conn.execute("SELECT * FROM products WHERE id = ?", (id,)).fetchone()
            if not old:
                return jsonify({"success": False, "message": "Product not found"}), 404

            conn.execute("DELETE FROM products WHERE id = ?", (id,))
            conn.execute(
                "INSERT INTO activity_logs (user_id, username, action, target, target_id, old_value) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session.get("user", {}).get("id"),
                    session.get("user", {}).get("username", "System"),
                    "delete",
                    "product",
                    id,
                    json.dumps(dict(old)),
                ),
            )
            conn.commit()
        return jsonify({"success": True, "message": "Product deleted successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


# --- Machine Routes ---
@app.route("/api/machines", methods=["GET", "POST"])
def handle_machines():
    if request.method == "GET":
        with get_db() as conn:
            machines = conn.execute("SELECT * FROM machines ORDER BY name ASC").fetchall()
            # Add image URLs to machines
            machines_with_images = []
            for m in machines:
                m_dict = dict(m)
                if m_dict["images"]:
                    image_list = json.loads(m_dict["images"])
                    m_dict["image_urls"] = [f"/uploads/{img}" for img in image_list]
                else:
                    m_dict["image_urls"] = []
                machines_with_images.append(m_dict)
            return jsonify(machines_with_images)

    if request.method == "POST":
        try:
            data = request.form.to_dict()
            files = request.files.getlist("images")
            filenames = []

            # Save uploaded images
            for file in files:
                if file and file.filename:
                    filename = secure_filename(f"{datetime.now().strftime("%Y%m%d_%H%M%S")}_{file.filename}")
                    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                    filenames.append(filename)

            with get_db() as conn:
                parent_id = data.get("parent_id")
                if parent_id == "" or parent_id == "null":
                    parent_id = None

                if "id" in data and data["id"] and data["id"] != "null":
                    # Update existing machine
                    old = conn.execute("SELECT * FROM machines WHERE id = ?", (data["id"],)).fetchone()
                    images_json = json.dumps(filenames) if filenames else data.get("images", "[]")

                    conn.execute(
                        """UPDATE machines 
                                    SET sn=?, model=?, name=?, stock=?, location=?, parent_id=?, images=?, updated_at=CURRENT_TIMESTAMP
                                    WHERE id=?""",
                        (
                            data["sn"],
                            data["model"],
                            data["name"],
                            int(data.get("stock", 1)),
                            data["location"],
                            parent_id,
                            images_json,
                            data["id"],
                        ),
                    )

                    conn.execute(
                        "INSERT INTO activity_logs (user_id, username, action, target, target_id, old_value, new_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            session.get("user", {}).get("id"),
                            session.get("user", {}).get("username", "System"),
                            "edit",
                            "machine",
                            data["id"],
                            json.dumps(dict(old)),
                            json.dumps(data),
                        ),
                    )
                else:
                    # Create new machine
                    conn.execute(
                        """INSERT INTO machines (sn, model, name, stock, location, parent_id, images)
                                    VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            data["sn"],
                            data["model"],
                            data["name"],
                            int(data.get("stock", 1)),
                            data["location"],
                            parent_id,
                            json.dumps(filenames),
                        ),
                    )

                    conn.execute(
                        "INSERT INTO activity_logs (user_id, username, action, target, new_value) VALUES (?, ?, ?, ?, ?)",
                        (
                            session.get("user", {}).get("id"),
                            session.get("user", {}).get("username", "System"),
                            "add",
                            "machine",
                            json.dumps(data),
                        ),
                    )

                conn.commit()
            return jsonify({"success": True, "message": "Machine saved successfully"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/machines/<int:id>", methods=["DELETE"])
def delete_machine(id):
    try:
        with get_db() as conn:
            old = conn.execute("SELECT * FROM machines WHERE id = ?", (id,)).fetchone()
            if not old:
                return jsonify({"success": False, "message": "Machine not found"}), 404

            # Delete all child machines (accessories) first
            conn.execute("DELETE FROM machines WHERE parent_id = ?", (id,))
            
            # Delete the main machine
            conn.execute("DELETE FROM machines WHERE id = ?", (id,))
            conn.execute(
                "INSERT INTO activity_logs (user_id, username, action, target, target_id, old_value) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    session.get("user", {}).get("id"),
                    session.get("user", {}).get("username", "System"),
                    "delete",
                    "machine",
                    id,
                    json.dumps(dict(old)),
                ),
            )
            conn.commit()
        return jsonify({"success": True, "message": "Machine deleted successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


# --- Transaction Routes ---
@app.route("/api/transactions", methods=["GET", "POST"])
def handle_transactions():
    if request.method == "GET":
        with get_db() as conn:
            txs = conn.execute(
                """SELECT t.*, u.username as operator 
                                  FROM transactions t 
                                  LEFT JOIN users u ON t.user_id = u.id 
                                  ORDER BY t.timestamp DESC"""
            ).fetchall()
            return jsonify([dict(t) for t in txs])

    if request.method == "POST":
        try:
            data = request.form.to_dict()
            files = request.files.getlist("images")
            filenames = []

            # Save uploaded images
            for file in files:
                if file and file.filename:
                    filename = secure_filename(f"{datetime.now().strftime("%Y%m%d_%H%M%S")}_{file.filename}")
                    file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))
                    filenames.append(filename)

            qty = float(data["quantity"])
            user_id = session.get("user", {}).get("id")
            item_id = int(data["item_id"])
            item_type = data["item_type"]
            tx_type = data["type"]

            with get_db() as conn:
                # Validate stock before dispensing
                if tx_type == "dispensing":
                    if item_type == "product":
                        product = conn.execute("SELECT * FROM products WHERE id = ?", (item_id,)).fetchone()
                        if not product or product["stock"] < qty:
                            return (
                                jsonify(
                                    {
                                        "success": False,
                                        "message": f"Insufficient stock. Available: {product["stock"] if product else 0} {product["unit"] if product else 'units'}",
                                    }
                                ),
                                400,
                            )
                    elif item_type == "machine":
                        machine = conn.execute("SELECT * FROM machines WHERE id = ?", (item_id,)).fetchone()
                        if not machine or machine["stock"] < qty:
                            return (
                                jsonify(
                                    {
                                        "success": False,
                                        "message": f"Insufficient stock. Available: {machine["stock"] if machine else 0} units",
                                    }
                                ),
                                400,
                            )

                # Update Stock
                if item_type == "product":
                    if tx_type == "receiving":
                        conn.execute("UPDATE products SET stock = stock + ? WHERE id = ?", (qty, item_id))
                    else:
                        conn.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (qty, item_id))

                elif item_type == "machine":
                    machine = conn.execute("SELECT * FROM machines WHERE id = ?", (item_id,)).fetchone()
                    
                    # สำหรับการเบิก: ต้องเลือกเฉพาะ Main Machine เท่านั้น
                    if tx_type == "dispensing" and machine and machine["parent_id"]:
                        parent_machine = conn.execute("SELECT name FROM machines WHERE id = ?", (machine["parent_id"],)).fetchone()
                        return (
                            jsonify(
                                {
                                    "success": False,
                                    "message": f"Cannot dispense accessory directly. Please dispense the main machine '{parent_machine['name']}' instead.",
                                }
                            ),
                            400,
                        )
                    
                    if tx_type == "receiving":
                        conn.execute("UPDATE machines SET stock = stock + ? WHERE id = ?", (qty, item_id))
                    else:
                        # เบิกเครื่องจักรหลัก
                        conn.execute("UPDATE machines SET stock = stock - ? WHERE id = ?", (qty, item_id))

                        # ตัดสต็อกอุปกรณ์พ่วงทั้งหมดแบบยกชุด
                        if machine and not machine["parent_id"]:
                            accessories = conn.execute("SELECT * FROM machines WHERE parent_id = ?", (item_id,)).fetchall()
                            for accessory in accessories:
                                # ตัดสต็อกอุปกรณ์พ่วง (ไม่ต้องเช็คว่ามีเพียงพอ เพราะจะตัดทั้งหมด)
                                conn.execute("UPDATE machines SET stock = stock - ? WHERE id = ?", (qty, accessory["id"]))
                                conn.execute(
                                    "INSERT INTO activity_logs (user_id, username, action, target, target_id, new_value) VALUES (?, ?, ?, ?, ?, ?)",
                                    (
                                        user_id,
                                        session.get("user", {}).get("username", "System"),
                                        "dispense_auto",
                                        f"Accessory: {accessory["name"]}",
                                        accessory["id"],
                                        f"-{qty} (Auto from {machine["name"]})",
                                    ),
                                )

                # Save Transaction
                conn.execute(
                    """INSERT INTO transactions (type, subtype, item_id, item_type, quantity, unit, location, sender, receiver, condition, images, note, user_id, status)
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        tx_type,
                        data["subtype"],
                        item_id,
                        item_type,
                        qty,
                        data["unit"],
                        data.get("location", ""),
                        data.get("sender", ""),
                        data.get("receiver", ""),
                        data.get("condition", "good"),
                        json.dumps(filenames),
                        data.get("note", ""),
                        user_id,
                        "completed",
                    ),
                )

                conn.commit()
            return jsonify({"success": True, "message": "Transaction recorded successfully"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400


# --- Sourcing Routes ---
@app.route("/api/sourcing", methods=["GET", "POST", "PUT"])
def handle_sourcing():
    if request.method == "GET":
        with get_db() as conn:
            sourcing = conn.execute("SELECT * FROM sourcing ORDER BY timestamp DESC").fetchall()
            return jsonify([dict(s) for s in sourcing])

    if request.method == "POST":
        try:
            data = request.json
            with get_db() as conn:
                conn.execute(
                    "INSERT INTO sourcing (item_id, item_type, item_name, requester, note) VALUES (?, ?, ?, ?, ?)",
                    (
                        data.get("item_id"),
                        data.get("item_type"),
                        data.get("item_name"),
                        session.get("user", {}).get("username", "System"),
                        data.get("note", ""),
                    ),
                )
                conn.commit()
            return jsonify({"success": True, "message": "Sourcing request created"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400

    if request.method == "PUT":
        try:
            data = request.json
            with get_db() as conn:
                conn.execute("UPDATE sourcing SET status = ? WHERE id = ?", (data["status"], data["id"]))
                conn.commit()
            return jsonify({"success": True, "message": "Sourcing status updated"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400


# --- Dashboard Routes ---
@app.route("/api/dashboard")
def dashboard_data():
    with get_db() as conn:
        product_count = conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        machine_count = conn.execute("SELECT COUNT(*) FROM machines").fetchone()[0]
        all_products = conn.execute("SELECT name, stock, unit, reorder_point FROM products").fetchall()
        low_stock = [dict(p) for p in all_products if p["stock"] <= p["reorder_point"]]
        current_month = datetime.now().strftime("%Y-%m")
        dispense_count = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE type='dispensing' AND timestamp LIKE ?",
            (f"{current_month}%",),
        ).fetchone()[0]
        
        # สถิติ 6 ประเภท
        # 1. จำนวนการรับเข้าเดือนนี้
        receive_count = conn.execute(
            "SELECT COUNT(*) FROM transactions WHERE type='receiving' AND timestamp LIKE ?",
            (f"{current_month}%",),
        ).fetchone()[0]
        
        # 2. จำนวนสินค้าที่มีสต็อก > 0
        in_stock_products = conn.execute("SELECT COUNT(*) FROM products WHERE stock > 0").fetchone()[0]
        
        # 3. จำนวนเครื่องจักรที่มีสต็อก > 0
        in_stock_machines = conn.execute("SELECT COUNT(*) FROM machines WHERE stock > 0").fetchone()[0]
        
        # 4. มูลค่าสินค้ารวม (จำนวน x ราคา - หากมีฟิลด์ราคา)
        total_items = conn.execute("SELECT SUM(stock) FROM products").fetchone()[0] or 0
        
        # 5. สภาพสินค้า: ดี/เสียหาย/ซ่อมแซม
        condition_stats = conn.execute(
            "SELECT condition, COUNT(*) as count FROM transactions WHERE type='receiving' GROUP BY condition"
        ).fetchall()
        condition_dict = {dict(c)["condition"]: dict(c)["count"] for c in condition_stats}
        
        # 6. ผู้ใช้ที่ทำรายการมากที่สุดเดือนนี้
        top_user = conn.execute(
            "SELECT operator, COUNT(*) as count FROM transactions WHERE timestamp LIKE ? GROUP BY operator ORDER BY count DESC LIMIT 1",
            (f"{current_month}%",),
        ).fetchone()
        top_user_name = dict(top_user)["operator"] if top_user else "N/A"
        top_user_count = dict(top_user)["count"] if top_user else 0

        return jsonify(
            {
                "product_count": product_count,
                "machine_count": machine_count,
                "all_products": [dict(p) for p in all_products],
                "low_stock_count": len(low_stock),
                "low_stock": low_stock,
                "dispense_count": dispense_count,
                # 6 สถิติเพิ่มเติม
                "receive_count": receive_count,
                "in_stock_products": in_stock_products,
                "in_stock_machines": in_stock_machines,
                "total_items": total_items,
                "condition_stats": condition_dict,
                "top_user": {"name": top_user_name, "count": top_user_count}
            }
        )


# --- Chart Data Routes ---
@app.route("/api/charts/dispensing-stats")
def dispensing_stats():
    """Get dispensing statistics by item type"""
    with get_db() as conn:
        # Products dispensing count
        product_dispensing = conn.execute(
            """SELECT p.name, COUNT(t.id) as count 
               FROM transactions t 
               JOIN products p ON t.item_id = p.id 
               WHERE t.type = 'dispensing' AND t.item_type = 'product' 
               GROUP BY t.item_id 
               ORDER BY count DESC"""
        ).fetchall()
        
        # Machines dispensing count
        machine_dispensing = conn.execute(
            """SELECT m.name, COUNT(t.id) as count 
               FROM transactions t 
               JOIN machines m ON t.item_id = m.id 
               WHERE t.type = 'dispensing' AND t.item_type = 'machine' 
               GROUP BY t.item_id 
               ORDER BY count DESC"""
        ).fetchall()
        
        return jsonify({
            "products": [{"name": dict(p)["name"], "count": dict(p)["count"]} for p in product_dispensing],
            "machines": [{"name": dict(m)["name"], "count": dict(m)["count"]} for m in machine_dispensing]
        })


# --- Settings Routes ---
@app.route("/api/settings", methods=["GET", "POST"])
def handle_settings():
    if request.method == "GET":
        with get_db() as conn:
            settings = conn.execute("SELECT * FROM settings").fetchall()
            return jsonify({s["key"]: s["value"] for s in settings})

    if request.method == "POST":
        try:
            data = request.json
            with get_db() as conn:
                for key, value in data.items():
                    conn.execute(
                        "INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
                        (key, str(value)),
                    )
                conn.commit()
            return jsonify({"success": True, "message": "Settings saved"})
        except Exception as e:
            return jsonify({"success": False, "message": str(e)}), 400


# --- Factory Reset Route ---
@app.route("/api/admin/factory-reset", methods=["POST"])
def factory_reset():
    """Reset all data to factory defaults"""
    try:
        user = session.get("user", {})
        if user.get("role") != "admin":
            return jsonify({"success": False, "message": "Only admins can perform factory reset"}), 403
        
        # Delete database and recreate
        if os.path.exists(app.config["DATABASE"]):
            os.remove(app.config["DATABASE"])
        
        # Clear uploads folder
        if os.path.exists(app.config["UPLOAD_FOLDER"]):
            shutil.rmtree(app.config["UPLOAD_FOLDER"])
            os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
        
        # Reinitialize database
        init_db()
        
        return jsonify({"success": True, "message": "Factory reset completed successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


# --- Backup Routes ---
@app.route("/api/admin/backup", methods=["POST"])
def create_backup():
    """Create a backup of all data"""
    try:
        user = session.get("user", {})
        if user.get("role") != "admin":
            return jsonify({"success": False, "message": "Only admins can create backups"}), 403
        
        # Create backup folder with timestamp
        now = datetime.now()
        backup_folder = f"backups/สำรองข้อมูล_{now.strftime('%d_%m_%Y_%H_%M_%S')}"
        os.makedirs(backup_folder, exist_ok=True)
        
        with get_db() as conn:
            # Export Products
            products = conn.execute("SELECT * FROM products").fetchall()
            df_products = pd.DataFrame([dict(p) for p in products])
            products_file = os.path.join(backup_folder, "สต็อกสินค้า.xlsx")
            df_products.to_excel(products_file, index=False)
            
            # Export Machines
            machines = conn.execute("SELECT * FROM machines").fetchall()
            df_machines = pd.DataFrame([dict(m) for m in machines])
            machines_file = os.path.join(backup_folder, "สต็อกเครื่องจักร.xlsx")
            df_machines.to_excel(machines_file, index=False)
            
            # Export Transactions
            txs = conn.execute("""SELECT t.*, u.username as operator 
                                  FROM transactions t 
                                  LEFT JOIN users u ON t.user_id = u.id""").fetchall()
            df_txs = pd.DataFrame([dict(t) for t in txs])
            txs_file = os.path.join(backup_folder, "ประวัติการทำรายการ.xlsx")
            df_txs.to_excel(txs_file, index=False)
            
            # Export Activity Logs
            logs = conn.execute("SELECT * FROM activity_logs").fetchall()
            df_logs = pd.DataFrame([dict(l) for l in logs])
            logs_file = os.path.join(backup_folder, "บันทึกกิจกรรม.xlsx")
            df_logs.to_excel(logs_file, index=False)
        
        # Copy images
        if os.path.exists(app.config["UPLOAD_FOLDER"]):
            images_backup = os.path.join(backup_folder, "รูปภาพ")
            shutil.copytree(app.config["UPLOAD_FOLDER"], images_backup)
        
        return jsonify({
            "success": True, 
            "message": f"Backup created successfully at {backup_folder}",
            "backup_path": backup_folder
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


# --- Reports Routes (Enhanced with monthly breakdown) ---
@app.route("/api/reports/inventory/products")
def report_inventory_products():
    try:
        with get_db() as conn:
            items = conn.execute("SELECT code, name, type, stock, unit, location, reorder_point, images FROM products ORDER BY name").fetchall()
            
            # Prepare data for DataFrame, including image URLs
            report_data = []
            for item in items:
                item_dict = dict(item)
                if item_dict["images"]:
                    image_list = json.loads(item_dict["images"])
                    item_dict["Image_URL"] = f"{request.url_root}uploads/{image_list[0]}" if image_list else ""
                else:
                    item_dict["Image_URL"] = ""
                del item_dict["images"]
                report_data.append(item_dict)

            df = pd.DataFrame(report_data)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                df.to_excel(writer, index=False, sheet_name="Product Inventory")
                workbook = writer.book
                worksheet = writer.sheets["Product Inventory"]
                for i, col in enumerate(df.columns):
                    worksheet.set_column(i, i, max(len(str(col)), df[col].astype(str).map(len).max()) + 2)

            output.seek(0)
            return send_file(output, as_attachment=True, download_name=f"product_inventory_{datetime.now().strftime("%Y%m%d")}.xlsx")
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/reports/inventory/machines")
def report_inventory_machines():
    try:
        with get_db() as conn:
            items = conn.execute("SELECT sn, model, name, stock, location, images FROM machines ORDER BY name").fetchall()
            
            report_data = []
            for item in items:
                item_dict = dict(item)
                if item_dict["images"]:
                    image_list = json.loads(item_dict["images"])
                    item_dict["Image_URL"] = f"{request.url_root}uploads/{image_list[0]}" if image_list else ""
                else:
                    item_dict["Image_URL"] = ""
                del item_dict["images"]
                report_data.append(item_dict)

            df = pd.DataFrame(report_data)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                df.to_excel(writer, index=False, sheet_name="Machine Inventory")
                workbook = writer.book
                worksheet = writer.sheets["Machine Inventory"]
                for i, col in enumerate(df.columns):
                    worksheet.set_column(i, i, max(len(str(col)), df[col].astype(str).map(len).max()) + 2)

            output.seek(0)
            return send_file(output, as_attachment=True, download_name=f"machine_inventory_{datetime.now().strftime("%Y%m%d")}.xlsx")
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/reports/transactions/products")
def report_transactions_products():
    try:
        with get_db() as conn:
            txs = conn.execute(
                """SELECT t.type, t.subtype, p.code, p.name, t.quantity, t.unit, t.sender, t.receiver, u.username, t.timestamp, t.images, t.note
                   FROM transactions t 
                   JOIN products p ON t.item_id = p.id 
                   LEFT JOIN users u ON t.user_id = u.id
                   WHERE t.item_type = 'product' 
                   ORDER BY t.timestamp DESC"""
            ).fetchall()
            
            report_data = []
            for tx in txs:
                tx_dict = dict(tx)
                if tx_dict["images"]:
                    image_list = json.loads(tx_dict["images"])
                    tx_dict["Image_URLs"] = ", ".join([f"{request.url_root}uploads/{img}" for img in image_list])
                else:
                    tx_dict["Image_URLs"] = ""
                del tx_dict["images"]
                report_data.append(tx_dict)

            df = pd.DataFrame(report_data)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                df.to_excel(writer, index=False, sheet_name="Product Transactions")
                workbook = writer.book
                worksheet = writer.sheets["Product Transactions"]
                for i, col in enumerate(df.columns):
                    worksheet.set_column(i, i, max(len(str(col)), df[col].astype(str).map(len).max()) + 2)

            output.seek(0)
            return send_file(output, as_attachment=True, download_name=f"product_transactions_{datetime.now().strftime("%Y%m%d")}.xlsx")
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/reports/transactions/machines")
def report_transactions_machines():
    try:
        with get_db() as conn:
            txs = conn.execute(
                """SELECT t.type, t.subtype, m.name as machine_name, m.sn, t.quantity, t.receiver, u.username, t.timestamp, t.images
                   FROM transactions t 
                   JOIN machines m ON t.item_id = m.id 
                   LEFT JOIN users u ON t.user_id = u.id
                   WHERE t.item_type = 'machine' 
                   ORDER BY t.timestamp DESC"""
            ).fetchall()
            
            report_data = []
            for tx in txs:
                tx_dict = dict(tx)
                if tx_dict["images"]:
                    image_list = json.loads(tx_dict["images"])
                    tx_dict["Image_URLs"] = ", ".join([f"{request.url_root}uploads/{img}" for img in image_list])
                else:
                    tx_dict["Image_URLs"] = ""
                del tx_dict["images"]
                report_data.append(tx_dict)

            df = pd.DataFrame(report_data)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                df.to_excel(writer, index=False, sheet_name="Machine Journey")
                workbook = writer.book
                worksheet = writer.sheets["Machine Journey"]
                for i, col in enumerate(df.columns):
                    worksheet.set_column(i, i, max(len(str(col)), df[col].astype(str).map(len).max()) + 2)

            output.seek(0)
            return send_file(output, as_attachment=True, download_name=f"machine_journey_{datetime.now().strftime("%Y%m%d")}.xlsx")
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


@app.route("/api/reports/transactions/all")
def report_all_transactions():
    try:
        with get_db() as conn:
            txs = conn.execute(
                """SELECT t.id, t.type, t.subtype, 
                   CASE 
                       WHEN t.item_type = 'product' THEN (SELECT name FROM products WHERE id = t.item_id)
                       WHEN t.item_type = 'machine' THEN (SELECT name FROM machines WHERE id = t.item_id)
                   END as item_name,
                   t.item_type, t.quantity, t.unit, t.location, t.sender, t.receiver, t.condition, t.note, u.username, t.timestamp, t.images
                   FROM transactions t 
                   LEFT JOIN users u ON t.user_id = u.id
                   ORDER BY t.timestamp DESC"""
            ).fetchall()
            
            report_data = []
            for tx in txs:
                tx_dict = dict(tx)
                if tx_dict["images"]:
                    image_list = json.loads(tx_dict["images"])
                    tx_dict["Image_URLs"] = ", ".join([f"{request.url_root}uploads/{img}" for img in image_list])
                else:
                    tx_dict["Image_URLs"] = ""
                del tx_dict["images"]
                report_data.append(tx_dict)

            df = pd.DataFrame(report_data)

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                df.to_excel(writer, index=False, sheet_name="All Transactions")
                workbook = writer.book
                worksheet = writer.sheets["All Transactions"]
                for i, col in enumerate(df.columns):
                    worksheet.set_column(i, i, max(len(str(col)), df[col].astype(str).map(len).max()) + 2)

            output.seek(0)
            return send_file(output, as_attachment=True, download_name=f"all_transactions_{datetime.now().strftime("%Y%m%d")}.xlsx")
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 400


# --- File Upload Routes ---
@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


# --- Main Route ---
@app.route("/")
def index():
    return render_template("index.html")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
