# app.py — pip install flask flask-cors requests
# run: python app.py
# optional env: TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

import os
import socket
import datetime
import requests
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder="static")
CORS(app)

# fallback to the token you provided; override with env var after revoking
TOKEN   = os.environ.get("TELEGRAM_TOKEN", "9005988198:AAHxLleSlmEqRyi78vQvHFkerC2B_S9gIEQ").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

PENDING = {}

# ─── telegram helpers ─────────────────────────────────────
def tg_api(method, **params):
    """call the telegram bot API via requests — no URL mangling"""
    try:
        r = requests.get(f"https://api.telegram.org/bot{TOKEN}/{method}",
                         params=params, timeout=8)
        return r.json()
    except Exception as e:
        print(f"[tg] {method} fail:", e)
        return {"ok": False}

def resolve_chat_id():
    """auto-detect chat id: delete stale webhook, then read getUpdates"""
    global CHAT_ID
    if CHAT_ID:
        return CHAT_ID
    print("[*] no TELEGRAM_CHAT_ID set — auto-detecting...")
    # kill any webhook blocking getUpdates
    tg_api("deleteWebhook")
    data = tg_api("getUpdates", timeout=10)
    if not data.get("ok"):
        print("[!] getUpdates failed:", data)
        print("[!] message your bot on telegram, then restart")
        return ""
    for upd in data.get("result", []):
        msg = upd.get("message") or upd.get("edited_message") or {}
        cid = (msg.get("chat") or {}).get("id")
        if cid:
            CHAT_ID = str(cid)
            name = (msg.get("chat") or {}).get("first_name", "")
            print(f"[+] auto-detected chat id: {CHAT_ID}  ({name})")
            return CHAT_ID
    print("[!] no messages found — open telegram, message your bot, restart")
    return ""

def tg_send(text):
    cid = resolve_chat_id()
    if not TOKEN or not cid:
        print("[!] telegram not configured — printing instead:\n", text)
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            json={"chat_id": cid, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=8,
        )
        if not r.ok:
            print("[tg] send fail:", r.status_code, r.text[:200])
        return r.ok
    except Exception as e:
        print("[tg] send fail:", e)
        return False

# ─── helpers ──────────────────────────────────────────────
def get_client_ip():
    fwd = request.headers.get("X-Forwarded-For", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.remote_addr or "unknown"

def reverse_dns(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return None

def geo_lookup(ip):
    fields = ",".join([
        "status","message","continent","continentCode","country","countryCode",
        "region","regionName","city","district","zip","lat","lon","timezone",
        "offset","currency","isp","org","as","asname","reverse","mobile","proxy",
        "hosting","query"
    ])
    try:
        url = f"http://ip-api.com/json/{ip}?fields={fields}"
        with requests.get(url, timeout=5) as r:
            d = r.json()
            if d.get("status") == "success":
                return d
            print("geo non-success:", d)
    except Exception as e:
        print("geo fail:", e)
    return {}

def esc(s):
    if s is None: return "—"
    return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")

def _batt(d):
    lvl = d.get("batteryLevel")
    if lvl is None: return "unavailable"
    return f"{round(lvl*100)}% ({'charging' if d.get('batteryCharging') else 'discharging'})"

def _net(d):
    t = d.get("networkType"); dl = d.get("networkDownlink"); rtt = d.get("networkRtt")
    parts = []
    if t: parts.append(t)
    if dl is not None: parts.append(f"{dl}Mbps")
    if rtt is not None: parts.append(f"{rtt}ms rtt")
    return " / ".join(parts) if parts else "unavailable"

def _storage(d):
    q = d.get("storageQuota"); u = d.get("storageUsage")
    if q is None: return "unavailable"
    qgb = q / (1024**3)
    ugb = (u or 0) / (1024**3)
    return f"{ugb:.2f} / {qgb:.1f} GB used"

def _fonts(d):
    f = d.get("fonts") or []
    if not f: return "unavailable"
    return f"{len(f)} detected ({', '.join(f[:6])}{'…' if len(f)>6 else ''})"

def _media(d):
    c = d.get("mediaDevices") or {}
    parts = []
    if c.get("audioinput") is not None:  parts.append(f"{c['audioinput']} mic")
    if c.get("videoinput") is not None:  parts.append(f"{c['videoinput']} cam")
    if c.get("audiooutput") is not None: parts.append(f"{c['audiooutput']} out")
    return ", ".join(parts) if parts else "unavailable"

def geo_block(ip, geo):
    return (
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📍 <b>LOCATION INTELLIGENCE</b>\n"
        f"🌐 <b>IP</b>        <code>{esc(ip)}</code>\n"
        f"🔁 <b>rDNS</b>      {esc(geo.get('reverse') or reverse_dns(ip))}\n"
        f"🌍 <b>Continent</b> {esc(geo.get('continent'))} ({esc(geo.get('continentCode'))})\n"
        f"🏳 <b>Country</b>   {esc(geo.get('country'))} ({esc(geo.get('countryCode'))})\n"
        f"🗺 <b>Region</b>    {esc(geo.get('regionName'))} ({esc(geo.get('region'))})\n"
        f"🏙 <b>City</b>      {esc(geo.get('city'))}"
        + (f" · {esc(geo.get('district'))}" if geo.get('district') else "") + "\n"
        f"📮 <b>Postal</b>    {esc(geo.get('zip'))}\n"
        f"🧭 <b>Coords</b>    {esc(geo.get('lat'))}, {esc(geo.get('lon'))}\n"
        f"🕒 <b>Timezone</b>  {esc(geo.get('timezone'))} (UTC{esc(geo.get('offset'))})\n"
        f"💱 <b>Currency</b>  {esc(geo.get('currency'))}\n"
        "··\n"
        f"📡 <b>ISP</b>       {esc(geo.get('isp'))}\n"
        f"🏢 <b>Org</b>       {esc(geo.get('org'))}\n"
        f"🛰 <b>ASN</b>       {esc(geo.get('as'))} — {esc(geo.get('asname'))}\n"
        f"📱 <b>Mobile</b>    {esc('yes' if geo.get('mobile') else 'no')}\n"
        f"🎭 <b>Proxy/VPN</b> {esc('yes' if geo.get('proxy') else 'no')}\n"
        f"☁️ <b>Hosting</b>   {esc('yes' if geo.get('hosting') else 'no')}"
    )

def device_block(data, ua):
    return (
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🖥 <b>DEVICE INTELLIGENCE</b>\n"
        f"🧾 <b>UA</b> <code>{esc(ua)}</code>\n"
        f"💻 <b>Platform</b>   {esc(data.get('platform'))}\n"
        f"🌐 <b>Language</b>   {esc(data.get('language'))} · [<i>{esc(', '.join(data.get('languages', []) or []))}</i>]\n"
        f"🕒 <b>TZ</b>         {esc(data.get('timezone'))}\n"
        f"🖥 <b>Screen</b>     {esc(data.get('screenW'))}×{esc(data.get('screenH'))} @ {esc(data.get('pixelRatio'))}x ({esc(data.get('colorDepth'))}-bit)\n"
        f"🪟 <b>Viewport</b>   {esc(data.get('windowW'))}×{esc(data.get('windowH'))}\n"
        f"🎮 <b>GPU</b>        {esc(data.get('gpuRenderer'))}\n"
        f"🔧 <b>Vendor</b>     {esc(data.get('gpuVendor'))}\n"
        f"🧠 <b>Cores</b>      {esc(data.get('hardwareConcurrency'))}  |  <b>RAM</b> {esc(data.get('deviceMemory'))}GB\n"
        f"🔋 <b>Battery</b>    {esc(_batt(data))}\n"
        f"📶 <b>Network</b>    {esc(_net(data))}\n"
        f"💾 <b>Storage</b>    {esc(_storage(data))}\n"
        f"🖐 <b>Touch</b>      {esc(data.get('touchPoints'))}\n"
        f"🍪 <b>Cookies</b>    {esc('enabled' if data.get('cookiesEnabled') else 'blocked')}\n"
        f"🎯 <b>DNT</b>        {esc(data.get('dnt') or 'off')}\n"
        "··\n"
        f"🔤 <b>Fonts</b>      {esc(_fonts(data))}\n"
        f"🎤 <b>Media</b>      {esc(_media(data))}\n"
        f"🗣 <b>Voices</b>     {esc(data.get('voiceCount'))} speech voices\n"
        f"📡 <b>WebRTC</b>     <code>{esc(', '.join(data.get('webrtcIPs', []) or []) or 'none')}</code>\n"
        f"🛡 <b>Adblock</b>    {esc('detected' if data.get('adblock') else 'none')}\n"
        "··\n"
        f"🖌 <b>Canvas</b>     <code>{esc(data.get('canvasHash'))}</code>\n"
        f"🎨 <b>WebGL</b>      <code>{esc(data.get('webglHash'))}</code>\n"
        f"🔑 <b>Audio</b>      <code>{esc(data.get('audioHash'))}</code>"
    )

# ─── routes ───────────────────────────────────────────────
@app.route("/")
def index():
    return send_from_directory("static", "index.html")

@app.route("/api/fingerprint", methods=["POST","OPTIONS"])
def fingerprint():
    if request.method == "OPTIONS": return "", 204
    data = request.get_json(force=True, silent=True) or {}
    ip = get_client_ip()
    geo = geo_lookup(ip)
    ua = request.headers.get("User-Agent","")

    sid = data.get("sessionId", "")
    if sid:
        PENDING[sid] = {"fp": data, "ip": ip, "geo": geo, "ua": ua,
                        "ts": datetime.datetime.utcnow().isoformat() + "Z"}
        if len(PENDING) > 500:
            for k in list(PENDING.keys())[:100]:
                PENDING.pop(k, None)

    msg = (
        "🔴 <b>NEW VISITOR — nullpoint</b>\n"
        + geo_block(ip, geo) + "\n"
        + device_block(data, ua) + "\n"
        f"⏱ {datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC"
    )
    tg_send(msg)
    print(f"[+] visitor {ip} — {geo.get('city')}, {geo.get('country')}")
    return jsonify({"ok": True, "sessionId": sid})

@app.route("/api/contact", methods=["POST","OPTIONS"])
def contact():
    if request.method == "OPTIONS": return "", 204
    data = request.get_json(force=True, silent=True) or {}
    ip = get_client_ip()
    geo = geo_lookup(ip)
    ua = request.headers.get("User-Agent","")

    name    = esc(data.get("name",""))
    email   = esc(data.get("email",""))
    phone   = esc(data.get("phone",""))
    role    = esc(data.get("role",""))
    country = esc(data.get("country",""))
    subject = esc(data.get("subject",""))
    message = esc(data.get("message",""))

    sid = data.get("sessionId", "")
    fp = data.get("fingerprint") or {}
    if sid and sid in PENDING:
        stored = PENDING.get(sid)
        fp = fp or stored["fp"]
        ip   = ip or stored["ip"]
        geo  = geo or stored["geo"]
        ua   = ua or stored["ua"]

    msg = (
        "✉️ <b>NEW APPLICATION — nullpoint</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "📝 <b>APPLICATION DATA</b>\n"
        f"👤 <b>Name</b>     {name}\n"
        f"📧 <b>Email</b>    {email}\n"
        f"📱 <b>Phone</b>    {phone}\n"
        f"🌍 <b>Country</b>  {country}\n"
        f"🎯 <b>Role</b>     {role}\n"
        f"📌 <b>Subject</b>  {subject}\n"
        "··\n"
        f"💬 <b>Message</b>\n{message}\n"
        + geo_block(ip, geo) + "\n"
        + device_block(fp, ua) + "\n"
        f"⏱ {datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC"
    )
    tg_send(msg)
    print(f"[+] application from {name} <{email}> {phone} — {ip}")
    return jsonify({"ok": True})

@app.route("/api/ping")
def ping():
    ok = tg_send("🟢 <b>nullpoint</b> — connection test")
    return jsonify({"telegram_ok": ok, "chat_id": CHAT_ID or "unresolved"})

@app.route("/api/whoami")
def whoami():
    """debug: prints telegram bot identity + resolved chat id"""
    me = tg_api("getMe")
    return jsonify({
        "bot": me.get("result") if me.get("ok") else me,
        "chat_id": resolve_chat_id() or "unresolved — message the bot, then restart",
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"[*] nullpoint starting on 0.0.0.0:{port}")
    if not TOKEN:
        print("[!] TELEGRAM_TOKEN missing — set env var or edit fallback in code")
    elif not CHAT_ID:
        print("[*] TELEGRAM_CHAT_ID not set — will auto-detect on first send")
        print("[*]   → open telegram, message your bot, then load the site")
    resolve_chat_id()  # warm attempt on boot
    app.run(host="0.0.0.0", port=port, debug=False)
