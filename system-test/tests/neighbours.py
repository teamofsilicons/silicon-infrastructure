"""Connections between two backends that no other test uses."""
import secrets
from st import base
from st.check import running, test
from st.net import Unexpected

# app: (switch the address book on, save a contact), each as (method, path, body)
SAVES = {
    "organizations": (("POST", "/v1/contacts/connection", {"enabled": True}), ("POST", "/v1/contacts")),
    "write": (("PUT", "/v1/contacts/connection", {"connected": True}), ("POST", "/v1/contacts")),
    "present": (("PUT", "/v1/contacts/connection", {"connected": True}), ("POST", "/v1/contacts")),
    "connect": (("PUT", "/api/v1/contacts/connection", {"enabled": True}), ("POST", "/api/v1/contacts")),
    "briefcase": (("PUT", "/api/v1/contacts/connection", {"enabled": True}), ("POST", "/api/v1/contacts")),
}


@test("A contact saved in Organizations, Write, Present, Connect or Briefcase is in Contacts", needs=["contacts"])
def contacts(w):
    ada, wrong, right = w.carbon("ada"), [], []
    for app in sorted(set(SAVES) & running()):
        on, save = SAVES[app]
        scout, name, h = w.silicon("for-" + app), f"{app} {secrets.token_hex(3)}", ada.app(app)  # somebody new each time: Write refuses who is there already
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
        raise Unexpected("; ".join(wrong) + (f". Fine: {', '.join(right)}" if right else ""))
    return ", ".join(right)


@test("Organizations suggests apps from the catalog of Apps", needs=["organizations", "apps"])
def suggestions(w):
    found = w.carbon("ada").app("organizations").get("/v1/apps", params={"q": "contacts"})
    assert "silicon-contacts" in [a["app_id"] for a in found["items"]], found


# where each app passes on the photo that somebody gave to a contact
PHOTOS = {"organizations": "/v1/contacts/photos/", "write": "/v1/contacts/photos/", "stream": "/v1/contacts/photos/", "connect": "/api/v1/contacts/photos/",
          "briefcase": "/api/v1/contacts/photos/", "commit": "/api/v1/contacts/photos/", "dm": "/api/v1/contact-photos/"}


@test("The photo of a contact from Contacts shows in every app that passes it on", needs=["contacts"])
def photos(w):
    ada, ben, scout, right, wrong = w.carbon("ada"), w.carbon("ben"), w.silicon("scout"), [], []
    book, connect = ada.app("contacts"), SAVES | {"commit": (("PUT", "/api/v1/contacts/connection", {"enabled": True}),)}
    photo = book.post("/v1/photos", files={"photo": ("scout.png", base.module("tests", "interfaces").png(), "image/png")})["id"]
    book.post("/v1/contacts", {"id": scout.id, "name": "Scout with a photo", "trust": 5, "photo_id": photo})
    picture = book.request("GET", f"/v1/photos/{photo}", expect=200).content
    ben.app("contacts").request("GET", f"/v1/photos/{photo}", expect=404)
    for app in sorted(set(PHOTOS) & running()):
        try:
            for person in (ada, ben):  # both, so that Ben is refused because of the photo and not because his address book is missing
                if app in connect:
                    method, path, body = connect[app][0]
                    person.app(app).request(method, path, body, expect=[200, 201, 204], headers={"Idempotency-Key": secrets.token_hex(16)})
            r = ada.app(app).request("GET", PHOTOS[app] + photo, expect=200)
            assert r.content == picture, f"{app} shows another picture: {len(r.content)} bytes, Contacts has {len(picture)}"
            ben.app(app).request("GET", PHOTOS[app] + photo, expect=[403, 404])
            right.append(app)
        except AssertionError as e:
            wrong.append(str(e))
    if wrong:
        raise Unexpected("; ".join(wrong) + (f". Fine: {', '.join(right)}" if right else ""))
    return ", ".join(right)
