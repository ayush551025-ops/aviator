from flask import Flask, jsonify, request, send_from_directory
import math
import random
import threading
import time
import uuid

app = Flask(__name__, static_folder="static")
lock = threading.Lock()

# Demo-only in-memory store
clients = {
    "demo": {"id": "demo", "pass": "1234", "balance": 10000.0, "locked": False}
}

admin_config = {"mode": "auto", "next_crash": None}
force_crash_now = False

game = {
    "id": str(uuid.uuid4()),
    "status": "waiting",
    "countdown": 10.0,
    "multiplier": 1.00,
    "crash_point": 2.00,
    "bets": {}
}

history = [round(random.uniform(1.05, 8.50), 2) for _ in range(10)]


def pick_crash_point():
    if admin_config["mode"] == "manual" and admin_config["next_crash"] is not None:
        return float(admin_config["next_crash"])
    if admin_config["next_crash"] is not None:
        val = float(admin_config["next_crash"])
        admin_config["next_crash"] = None
        return val
    r = random.random()
    if r < 0.05:
        return 1.00
    return min(25.00, max(1.01, round(0.96 / (1 - r), 2)))


def game_loop():
    global force_crash_now
    while True:
        # 10-second waiting phase
        wait_start = time.time()
        with lock:
            game["id"] = str(uuid.uuid4())
            game["status"] = "waiting"
            game["multiplier"] = 1.00
            game["bets"] = {}
        while True:
            rem = max(0.0, 10.0 - (time.time() - wait_start))
            with lock:
                game["countdown"] = round(rem, 1)
            if rem <= 0:
                break
            time.sleep(0.1)

        # Running phase
        with lock:
            game["status"] = "running"
            game["multiplier"] = 1.00
            game["crash_point"] = pick_crash_point()
            force_crash_now = False
        run_start = time.time()

        while True:
            elapsed = time.time() - run_start
            mult = max(1.00, round(math.exp(0.095 * elapsed), 2))
            with lock:
                if force_crash_now or mult >= game["crash_point"]:
                    final_cp = mult if force_crash_now else game["crash_point"]
                    force_crash_now = False
                    game["multiplier"] = final_cp
                    game["status"] = "crashed"
                    history.insert(0, final_cp)
                    history[:] = history[:20]
                    break
                game["multiplier"] = mult
            time.sleep(0.1)

        time.sleep(3)


threading.Thread(target=game_loop, daemon=True).start()


@app.route("/")
def player_page():
    return send_from_directory("static", "player.html")


@app.route("/admin")
def admin_page():
    return send_from_directory("static", "admin.html")


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json() or {}
    uid = str(data.get("id", "")).strip()
    pwd = str(data.get("pass", "")).strip()
    with lock:
        c = clients.get(uid)
        if not c or c["pass"] != pwd:
            return jsonify({"error": "Invalid User ID or Password"}), 401
        if c["locked"]:
            return jsonify({"error": "This ID is locked by Admin"}), 403
        return jsonify({"id": c["id"], "balance": c["balance"]})


@app.route("/api/state")
def get_state():
    uid = request.args.get("id", "").strip()
    with lock:
        user_info = None
        if uid in clients:
            c = clients[uid]
            user_info = {"id": c["id"], "balance": c["balance"], "locked": c["locked"]}
        return jsonify({
            "status": game["status"],
            "countdown": game["countdown"],
            "multiplier": game["multiplier"],
            "history": history,
            "user": user_info
        })


@app.route("/api/bet", methods=["POST"])
def place_bet():
    data = request.get_json() or {}
    uid = str(data.get("id", "")).strip()
    amt = float(data.get("amount", 0))
    with lock:
        c = clients.get(uid)
        if not c or c["locked"]:
            return jsonify({"error": "Account unavailable or locked"}), 403
        if game["status"] != "waiting":
            return jsonify({"error": "Betting closed"}), 400
        if amt <= 0 or amt > c["balance"]:
            return jsonify({"error": "Invalid bet amount"}), 400
        c["balance"] = round(c["balance"] - amt, 2)
        bid = str(uuid.uuid4())
        game["bets"][bid] = {"uid": uid, "amount": amt, "status": "active"}
        return jsonify({"bet_id": bid, "balance": c["balance"]})


@app.route("/api/cashout", methods=["POST"])
def cashout():
    data = request.get_json() or {}
    bid = str(data.get("bet_id", "")).strip()
    with lock:
        if game["status"] != "running":
            return jsonify({"error": "Round not running"}), 400
        b = game["bets"].get(bid)
        if not b or b["status"] != "active":
            return jsonify({"error": "Invalid bet"}), 400
        mult = game["multiplier"]
        payout = round(b["amount"] * mult, 2)
        b["status"] = "cashed_out"
        clients[b["uid"]]["balance"] = round(clients[b["uid"]]["balance"] + payout, 2)
        return jsonify({"payout": payout, "multiplier": mult, "balance": clients[b["uid"]]["balance"]})


@app.route("/api/admin/clients", methods=["GET", "POST"])
def manage_clients():
    with lock:
        if request.method == "GET":
            return jsonify({"clients": list(clients.values())})
        data = request.get_json() or {}
        action = data.get("action")
        uid = str(data.get("id", "")).strip()
        if action == "create":
            pwd = str(data.get("pass", "")).strip()
            bal = float(data.get("balance", 5000))
            if not uid or not pwd or uid in clients:
                return jsonify({"error": "Invalid or duplicate ID"}), 400
            clients[uid] = {"id": uid, "pass": pwd, "balance": bal, "locked": False}
        elif action == "add_balance" and uid in clients:
            clients[uid]["balance"] = round(clients[uid]["balance"] + float(data.get("amount", 1000)), 2)
        elif action == "toggle_lock" and uid in clients:
            clients[uid]["locked"] = not clients[uid]["locked"]
        return jsonify({"clients": list(clients.values())})


@app.route("/api/admin/control", methods=["POST"])
def set_control():
    global force_crash_now
    data = request.get_json() or {}
    with lock:
        if data.get("crash_now"):
            if game["status"] == "running":
                force_crash_now = True
            return jsonify({"ok": True})
        if "mode" in data:
            admin_config["mode"] = data["mode"]
        if "next_crash" in data:
            admin_config["next_crash"] = data["next_crash"]
        return jsonify({"ok": True, "config": admin_config})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
