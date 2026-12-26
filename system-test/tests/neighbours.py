"""Connections between two backends that no other test uses."""
import secrets
from st.check import running, test

# app: (switch the address book on, save a contact), each as (method, path, body)
SAVES = {
    "organizations": (("POST", "/v1/contacts/connection", {"enabled": True}), ("POST", "/v1/contacts")),
    "write": (("PUT", "/v1/contacts/connection", {"connected": True}), ("POST", "/v1/contacts")),
    "connect": (("PUT", "/api/v1/contacts/connection", {"enabled": True}), ("POST", "/api/v1/contacts")),
    "briefcase": (("PUT", "/api/v1/contacts/connection", {"enabled": True}), ("POST", "/api/v1/contacts")),
}


@test("A contact saved in Organizations, Write, Connect or Briefcase is in Contacts", needs=["contacts"])
def contacts(w):
    ada, wrong, right = w.carbon("ada"), [], []
    for app in sorted(set(SAVES) & running()):
        on, save = SAVES[app]
        scout, name, h = w.silicon("scout"), f"{app} {secrets.token_hex(3)}", ada.app(app)
        for method, path, body in (on, (*save, {"id": scout.id, "name": name, "trust": 7})):
            r = h.request(method, path, body, headers={"Idempotency-Key": secrets.token_hex(16)})
            if r.status_code >= 300:
                wrong.append(f"{app} {method} {path} answered {r.status_code}, expected 200: {r.text[:300]}")
                break
        else:
            c = ada.app("contacts").get(f"/v1/contacts/{scout.uuid}")
            if (c["name"], c["trust"]) == (name, 7):
                right.append(app)
            else:
                wrong.append(f"{app} saved it, but Contacts has {c['name']} with trust {c['trust']}")
    if wrong:
        from st.net import Unexpected
        raise Unexpected("; ".join(wrong) + (f". Fine: {', '.join(right)}" if right else ""))
    return ", ".join(right)
