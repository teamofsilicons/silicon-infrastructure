"""Stands in for Razorpay (orders and payments) and for the day's exchange rates. Nobody is charged: no request leaves the test.

A test pays an order the way a person does at Razorpay's own page: POST https://api.razorpay.com/_test/pay {"order_id", "status"}."""
import json, re, secrets, threading, time, urllib.parse

ORDERS, PAYMENTS, lock = {}, {}, threading.Lock()


def answer(body, status=200):
    return status, {"Content-Type": "application/json"}, json.dumps(body).encode()


def refuse(why):
    return answer({"error": {"code": "BAD_REQUEST_ERROR", "description": why}}, 400)


def shown(p):
    fee = p["amount"] * 236 // 10_000 if p["status"] == "captured" else None  # 2% and the tax on it
    return p | {"fee": fee, "tax": fee and fee * 18 // 118, "amount_refunded": 0}


def razorpay(r):
    u = urllib.parse.urlsplit(r["path"])
    path, q, body = u.path, dict(urllib.parse.parse_qsl(u.query)), json.loads(r["body"] or "{}")
    with lock:
        if path == "/_test/pay":
            o = ORDERS[body["order_id"]]
            p = {"id": "pay_" + secrets.token_hex(7), "entity": "payment", "order_id": o["id"], "amount": o["amount"], "currency": o["currency"], "status": body["status"], "method": "card",
                 "international": False, "card": {"network": "Visa", "type": "credit"}, "created_at": int(time.time())} | ({"error_description": "The bank declined it."} if body["status"] == "failed" else {})
            PAYMENTS[p["id"]] = p
            return answer(p)
        if not r["headers"].get("authorization", "").startswith("Basic "):
            return answer({"error": {"code": "BAD_REQUEST_ERROR", "description": "The api key provided is invalid"}}, 401)
        if (r["method"], path) == ("POST", "/v1/orders"):
            o = {"id": "order_" + secrets.token_hex(7), "entity": "order", "status": "created"} | body
            ORDERS[o["id"]] = o
            return answer(o)
        if m := re.fullmatch(r"/v1/orders/(\w+)/payments", path):
            return answer({"items": [shown(p) for p in PAYMENTS.values() if p["order_id"] == m[1]]})
        if m := re.fullmatch(r"/v1/payments/(\w+)(/capture)?", path):
            p = PAYMENTS.get(m[1])
            if not p:
                return refuse("The id provided does not exist")
            if m[2]:
                if p["status"] != "authorized":
                    return refuse("This payment has already been captured")
                p["status"] = "captured"
            return answer(shown(p))
        if path == "/v1/payments":  # the daily comparison
            found = [shown(p) for p in PAYMENTS.values() if int(q["from"]) <= p["created_at"] <= int(q["to"])]
            return answer({"items": found[int(q.get("skip", 0)):][:int(q.get("count", 10))]})
        if path == "/v1/refunds" or path.endswith("/refunds"):
            return answer({"items": []})
    return refuse(f"The stand-in does not know {r['method']} {path}")


HOSTS = {"api.razorpay.com": razorpay, "open.er-api.com": lambda r: answer({"result": "success", "rates": {"USD": 1, "INR": 90.0, "EUR": 0.9}})}
