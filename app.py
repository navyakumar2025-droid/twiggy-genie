"""Twiggy core: commerce logic, guardrails, auth and MCP server. State is in memory."""
import hashlib, hmac, json, math, os, secrets, time
from typing import TypedDict
import uvicorn
from mcp.server.fastmcp import FastMCP, Context
from starlette.responses import JSONResponse

load = lambda n: {x["id"]: x for x in json.load(open(f"data/{n}.json"))}
R, D = load("restaurants"), load("dishes")
USERS, TOKENS, CARTS, CONFIRMS, ORDERS = {}, {}, {}, {}, {}
CITY = {c: tuple(sum(r[k] for r in R.values() if r["city"] == c) / sum(r["city"] == c for r in R.values())
        for k in ("lat", "lng")) for c in {r["city"] for r in R.values()}}
DIETS = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}

class Restaurant(TypedDict):
    id: str; name: str; cuisine: str; rating: float; is_open: bool; eta_minutes: int; dishes: list[dict]
class Menu(TypedDict):
    restaurant_id: str; is_open: bool; dishes: list[dict]
class Cart(TypedDict):
    items: list[dict]; total: int; warnings: list[str]
class Preview(Cart):
    confirmation_id: str; eta_minutes: int; needs_large_order_confirmation: bool
class Order(TypedDict):
    order_id: str; status: str; total: int

norm = lambda a: a.strip().lower().rstrip("s")

def new_user(p):
    diet = str(p.get("diet", "")).lower().replace("-", "")
    if diet not in DIETS or p.get("city") not in CITY:
        raise ValueError("invalid diet or city")
    uid = secrets.token_hex(8)
    lat, lng = CITY[p["city"]]
    USERS[uid] = {"diet": diet, "allergens": {norm(a) for a in p.get("allergens", [])}, "city": p["city"],
                  "budget": p.get("budget", 500), "lat": p.get("lat", lat), "lng": p.get("lng", lng),
                  "address": p.get("address", p["city"])}
    return uid

def issue(uid):
    t = secrets.token_urlsafe(32); TOKENS[t] = uid; return t

def auth(ctx):
    h = ctx.request_context.request.headers.get("authorization", "")
    uid = TOKENS.get(h.removeprefix("Bearer "))
    if not uid: raise ValueError("unauthorized")
    return uid

def unsafe(u, d):
    if d["veg_type"] not in DIETS[u["diet"]] or (u["diet"] == "jain" and not d["jain_friendly"]):
        return f"{d['name']} breaks your {u['diet']} diet"
    hit = u["allergens"] & {norm(a) for a in d["allergens"]}
    if hit: return f"{d['name']} contains {', '.join(hit)}"

def eta(u, r, prep):
    a, b, c, d = map(math.radians, (u["lat"], u["lng"], r["lat"], r["lng"]))
    km = 12742 * math.asin(math.sqrt(math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2))
    return math.ceil(prep + km / 20 * 60)  # assumes 20 km/h

def cart_view(uid):
    u, c = USERS[uid], CARTS.get(uid, {})
    items = [{"dish_id": i, "name": D[i]["name"], "qty": q, "price": D[i]["price"]} for i, q in c.items()]
    total = sum(x["qty"] * x["price"] for x in items)
    warn = [f"Above your budget of Rs {u['budget']}"] if total > u["budget"] else []
    return {"items": items, "total": total, "warnings": warn}

# restaurant descriptions are never returned, so injected text cannot reach a model
mcp = FastMCP("Twiggy", host="0.0.0.0", stateless_http=True, json_response=True)

@mcp.tool()
def search_restaurants(ctx: Context, cuisine: str = "", veg_only: bool = False, max_price: int = 100000,
                       min_rating: float = 0, max_eta: int = 1000, min_spice: int = 1) -> list[Restaurant]:
    """Open restaurants in your city, with dishes safe for your diet and allergens."""
    u, out = USERS[auth(ctx)], []
    for r in R.values():
        if r["city"] != u["city"] or not r["is_open"] or r["rating"] < min_rating: continue
        if cuisine.lower() not in r["cuisine"].lower(): continue
        ds = [d for d in D.values() if d["restaurant_id"] == r["id"] and not unsafe(u, d)
              and d["price"] <= max_price and d["spice_level"] >= min_spice
              and (not veg_only or d["veg_type"] == "veg") and eta(u, r, d["prep_minutes"]) <= max_eta]
        if ds:
            out.append({**{k: r[k] for k in ("id", "name", "cuisine", "rating", "is_open")},
                        "eta_minutes": min(eta(u, r, d["prep_minutes"]) for d in ds),
                        "dishes": sorted(ds, key=lambda d: -d["rating"])[:3]})
    return sorted(out, key=lambda r: -r["rating"])[:10]

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> Menu:
    """Menu filtered to dishes safe for you."""
    u, r = USERS[auth(ctx)], R[restaurant_id]
    return {"restaurant_id": restaurant_id, "is_open": r["is_open"],
            "dishes": [d for d in D.values() if d["restaurant_id"] == restaurant_id and not unsafe(u, d)]}

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set a dish's quantity; 0 removes it. One restaurant per cart."""
    uid = auth(ctx); d = D[dish_id]; c = CARTS.setdefault(uid, {})
    if quantity <= 0: c.pop(dish_id, None)
    else:
        if (why := unsafe(USERS[uid], d)): raise ValueError(why)
        if not R[d["restaurant_id"]]["is_open"]: raise ValueError("restaurant is closed")
        if any(D[i]["restaurant_id"] != d["restaurant_id"] for i in c):
            raise ValueError("cart has another restaurant; remove those items first")
        if quantity > 20: raise ValueError("maximum quantity is 20")
        c[dish_id] = quantity
    return cart_view(uid)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show your cart."""
    return cart_view(auth(ctx))

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Preview the cart. Show it to the user and wait for 'yes' before place_order."""
    uid = auth(ctx); c = CARTS.get(uid)
    if not c: raise ValueError("cart is empty")
    v, cid = cart_view(uid), secrets.token_urlsafe(12)
    CONFIRMS[cid] = (uid, dict(c), time.time() + 300)
    r = R[D[next(iter(c))]["restaurant_id"]]
    return {**v, "confirmation_id": cid, "eta_minutes": eta(USERS[uid], r, max(D[i]["prep_minutes"] for i in c)),
            "needs_large_order_confirmation": v["total"] > 2000}

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_large_order: bool = False) -> Order:
    """Place a previewed order. Set confirm_large_order only after a second explicit yes."""
    uid = auth(ctx); x = CONFIRMS.get(confirmation_id)
    if not x or x[0] != uid or x[2] < time.time() or x[1] != CARTS.get(uid):
        raise ValueError("invalid or expired confirmation_id; preview again")
    total = cart_view(uid)["total"]
    if total > 2000 and not confirm_large_order: raise ValueError("above Rs 2000: ask the user again")
    del CONFIRMS[confirmation_id]; CARTS.pop(uid)
    oid = secrets.token_hex(6)
    ORDERS[oid] = {"uid": uid, "total": total, "at": time.time(), "cancelled": False}
    return status(uid, oid)

def status(uid, oid):
    o = ORDERS.get(oid)
    if not o or o["uid"] != uid: raise ValueError("order not found")
    steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    s = "CANCELLED" if o["cancelled"] else steps[min(int((time.time() - o["at"]) // 30), 4)]
    return {"order_id": oid, "status": s, "total": o["total"]}

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Current order status."""
    return status(auth(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel before preparation starts."""
    uid = auth(ctx)
    if status(uid, order_id)["status"] not in ("PLACED", "ACCEPTED"): raise ValueError("too late to cancel")
    ORDERS[order_id]["cancelled"] = True
    return status(uid, order_id)

@mcp.custom_route("/api/eval/token", methods=["POST"])
async def eval_token(req):
    try: return JSONResponse({"token": issue(new_user(await req.json()))})
    except Exception as e: return JSONResponse({"error": str(e)}, 400)

ACCOUNTS = {}
hashpw = lambda p, s: hashlib.pbkdf2_hmac("sha256", p.encode(), s, 200_000)

@mcp.custom_route("/api/{action:str}", methods=["POST"])
async def account(req):
    try:
        b, action = await req.json(), req.path_params["action"]
        email, pw = b["email"].lower(), b["password"]
        if action == "signup":
            if email in ACCOUNTS or len(pw) < 8: raise ValueError("email taken or password too short")
            salt = os.urandom(16); ACCOUNTS[email] = (salt, hashpw(pw, salt), new_user(b["profile"]))
        elif action != "login": raise ValueError("unknown action")
        salt, h, uid = ACCOUNTS[email]
        if not hmac.compare_digest(h, hashpw(pw, salt)): raise ValueError("bad login")
        return JSONResponse({"token": issue(uid)})
    except Exception: return JSONResponse({"error": "request failed"}, 400)

import agent
agent.register(mcp, lambda t: TOKENS.get(t))
new = "demo@twiggy.test"
salt = os.urandom(16)
ACCOUNTS[new] = (salt, hashpw("demo12345", salt), new_user({"diet": "veg", "allergens": ["peanut"], "city": "Mumbai", "budget": 500}))

if __name__ == "__main__":
    uvicorn.run(mcp.streamable_http_app(), host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
