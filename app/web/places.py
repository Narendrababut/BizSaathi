"""/app/places: where stock is kept (engines/places.py), and /app/find: "where is X?" by name, voice or photo.

Owner and staff both: staff arrange the racks and look things up for customers. No money is shown here.
Photos and video frames go to the AI (app/ai/shelf.py) only to SUGGEST which items are on a rack; the owner ticks
them and taps Save (invariant 9). Finding an item never needs the AI, except "find by photo", which reads what the
product in the photo is (1 doc_ai unit, like a bill photo). Every lookup is scoped to v.business.id."""

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.claude import AIError
from app.ai.shelf import MAX_IMAGES
from app.billing import plans
from app.db import get_session
from app.engines import matching, places
from app.engines.places import PlaceError
from app.models import Item, MediaAsset, ShopPlace
from app.promote import media
from app.web.deps import Viewer, audit, back, fail, get_now, render, shop_ai_client, shop_viewer, viewer
from app.web.pages import shop_post
from app.web.promote import _asset

router = APIRouter(prefix="/app", tags=["web-places"])
MAX_BYTES = 12 * 1024 * 1024
PHOTO_SIDE = 1280  # enough to read labels on a rack; keeps the AI call and the stored photo small


def get_place_ai(v: Viewer = Depends(viewer)):
    """None unless the server has AI and this shop switched it on. Overridden in tests. Anything with
    see_items(images, names, meter, one_product) -> list of labels."""
    return shop_ai_client(v)


def _place(db: Session, v: Viewer, place_id: int) -> ShopPlace:
    p = places.get(db, v.business, place_id)
    if p is None:
        raise HTTPException(404, v.t("not_found"))
    return p


def _names(db: Session, v: Viewer) -> list[str]:
    return list(db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))
                           .order_by(Item.name).limit(1000)))


def _photo_ids(place: ShopPlace) -> list[int]:
    ids = [int(x) for x in (place.photo_ids or []) if str(x).isdigit()]
    return ids or ([place.photo_id] if place.photo_id else [])


def _photo_urls(db: Session, place: ShopPlace) -> list[str]:
    """Every picture of the place (photos taken, or the frames of its video), first = the cover."""
    ids = _photo_ids(place)
    if not ids:
        return []
    rows = {a.id: a for a in db.scalars(select(MediaAsset).where(MediaAsset.id.in_(ids),
                                                                 MediaAsset.business_id == place.business_id))}
    return [f"/app/places/photo/{rows[i].token}" for i in ids if i in rows]


def _photo_url(db: Session, place: ShopPlace) -> str:
    urls = _photo_urls(db, place) if place.photo_id else []
    return urls[0] if urls else ""


def _keep_photos(db: Session, v: Viewer, place: ShopPlace, images: list[bytes], source: str, now: datetime) -> None:
    """The new pictures replace the place's old ones (the newest view of the rack is what people need)."""
    ids = [_asset(db, v.business.id, "photo", "image/jpeg", img, now).id for img in images]
    place.photo_id, place.photo_ids, place.from_video = ids[0], ids, source == "video"


async def _photos(uploads: list[UploadFile] | None) -> list[bytes] | None:
    """Uploaded photos (video frames arrive as photos: app.js cuts them in the browser), cleaned of EXIF/location
    and shrunk. [] = nothing chosen; None = something that isn't a usable photo."""
    out = []
    for u in [u for u in (uploads or []) if u is not None and u.filename][:MAX_IMAGES]:
        cleaned = media.clean_photo(await u.read(MAX_BYTES + 1), max_bytes=MAX_BYTES, side=PHOTO_SIDE)
        if cleaned is None:
            return None
        out.append(cleaned)
    return out


def _ai_left(db: Session, v: Viewer, now: datetime) -> int:
    used, limit = plans.usage(db, v.business, "doc_ai", now)
    return max(limit - used, 0)


def _see(db: Session, v: Viewer, now: datetime, ai, images: list[bytes], one_product: bool = False
         ) -> tuple[list[str] | None, str]:
    """(labels, problem): problem is '' | place_ai_off | place_ai_limit | place_ai_failed."""
    if ai is None or not hasattr(ai, "see_items"):
        return None, "place_ai_off"
    b = v.business
    if not plans.consume(db, b, "doc_ai", now)[0]:
        return None, "place_ai_limit"
    try:
        labels = ai.see_items(images, _names(db, v), plans.meter_for(db, b, now), one_product)
    except AIError:
        labels = None
    db.commit()  # keep the usage count and the cost, whatever the answer
    return (labels, "") if labels is not None else (None, "place_ai_failed")


def _problem(db: Session, v: Viewer, now: datetime, key: str) -> str:
    return v.t(key, n=plans.usage(db, v.business, "doc_ai", now)[1]) if key == "place_ai_limit" else v.t(key)


# ---------------- places ----------------

@router.get("/places")
def place_list(request: Request, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
               ai=Depends(get_place_ai), now: datetime = Depends(get_now)):
    rows = places.places(db, v.business)
    return render(request, "places.html", v, tab="more", rows=rows, counts=places.counts(db, v.business),
                  photos={p.id: _photo_url(db, p) for p in rows}, ai_on=ai is not None,
                  ai_left=_ai_left(db, v, now))


@router.post("/places")
async def place_add(request: Request, name: str = Form(""), note: str = Form(""), source: str = Form(""),
                    photo: list[UploadFile] | None = File(None), v: Viewer = Depends(shop_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now), ai=Depends(get_place_ai)):
    images = await _photos(photo)
    if images is None:
        raise fail("/app/places", v.t("place_bad_photo"))
    try:
        p = places.add(db, v.business, name, note, None, at=now)
    except PlaceError as e:
        db.rollback()
        raise fail("/app/places", v.t(f"place_err_{e}")) from None
    if images:
        _keep_photos(db, v, p, images, source, now)
    audit(db, v, "place_add", p.name, now)
    db.commit()
    if not images:
        raise back(f"/app/places/{p.id}#additem", v.t("place_saved_add"))
    return _check(request, v, db, now, ai, p, images)


def _check(request: Request, v: Viewer, db: Session, now: datetime, ai, p: ShopPlace, images: list[bytes]):
    """AI reads the photos -> the tick list. Without AI (or over the limit) -> the place page to add by name."""
    labels, problem = _see(db, v, now, ai, images)
    if problem:  # the place and its photos are saved either way: a tip, not a red "not saved" box
        raise back(f"/app/places/{p.id}#additem", _problem(db, v, now, problem), "info")
    items = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))))
    seen = places.match_seen(labels or [], items)
    audit(db, v, "place_read", f"{p.name}: {len(labels or [])} seen", now)
    db.commit()
    spots = {x.id: x.name for x in places.places(db, v.business)}
    return render(request, "place_check.html", v, tab="more", p=p, photos=_photo_urls(db, p),
                  matched=[s for s in seen if s.item],
                  unknown=[s.label for s in seen if s.item is None], spots=spots)


@router.get("/places/photo/{token}")
def place_photo(token: str, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    a = db.scalar(select(MediaAsset).where(MediaAsset.token == token, MediaAsset.business_id == v.business.id,
                                           MediaAsset.kind == "photo"))
    used = a is not None and any(a.id in _photo_ids(x) for x in places.places(db, v.business))
    if not used:  # only place photos here (promotion photos stay owner-only on /app/media)
        raise HTTPException(404, v.t("not_found"))
    return Response(a.data, media_type=a.mime, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/places/{place_id:int}")
def place_view(request: Request, place_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
               ai=Depends(get_place_ai), now: datetime = Depends(get_now)):
    p = _place(db, v, place_id)
    return render(request, "place.html", v, tab="more", p=p, items=places.items_at(db, v.business, p),
                  photos=_photo_urls(db, p), ai_on=ai is not None, ai_left=_ai_left(db, v, now))


@router.post("/places/{place_id:int}/read")
async def place_read(request: Request, place_id: int, photo: list[UploadFile] | None = File(None),
                     source: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now), ai=Depends(get_place_ai)):
    p = _place(db, v, place_id)
    images = await _photos(photo)
    if not images:
        raise fail(f"/app/places/{p.id}", v.t("place_bad_photo"))
    _keep_photos(db, v, p, images, source, now)  # the newest view
    db.commit()
    return _check(request, v, db, now, ai, p, images)


@router.post("/places/{place_id:int}/items")
async def place_items(request: Request, place_id: int, v: Viewer = Depends(shop_post),
                      db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Ticked items (it=<id>, from the check page) and/or one typed name (name=, from the place page)."""
    p = _place(db, v, place_id)
    form = await request.form()
    ids = [int(x) for x in form.getlist("it") if str(x).isdigit()]
    typed = " ".join(str(form.get("name", "")).split())[:80]
    if typed:
        items = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))))
        it = next((x for x in items if x.name.lower() == typed.lower()), None)
        if it is None:
            m = matching.similar(typed, [x.name for x in items])
            it = next((x for x in items if m is not None and m.same and x.name == m.name), None)
        if it is None:
            raise fail(f"/app/places/{p.id}", v.t("place_no_item", name=typed))
        ids.append(it.id)
    moved = places.put(db, v.business, p, ids)
    audit(db, v, "place_items", f"{p.name}: {len(moved)}", now)
    db.commit()
    raise back(f"/app/places/{p.id}", v.t("place_moved", n=len(moved), name=p.name))


@router.post("/places/{place_id:int}/off")
def place_off(place_id: int, item_id: int = Form(0), v: Viewer = Depends(shop_post),
              db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = _place(db, v, place_id)
    it = places.take_off(db, v.business, p, item_id)
    if it is not None:
        audit(db, v, "place_off", f"{p.name}: {it.name}", now)
        db.commit()
    raise back(f"/app/places/{p.id}", v.t("saved"))


@router.post("/places/{place_id:int}/remove")
def place_remove(place_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    p = _place(db, v, place_id)
    audit(db, v, "place_remove", p.name, now)
    places.remove(db, v.business, p)
    db.commit()
    raise back("/app/places", v.t("place_deleted"))


# ---------------- where is X? ----------------

def _results(request: Request, v: Viewer, db: Session, q: str, found: list, seen: list[str] | None = None,
             none_msg: str = ""):
    photos = {f.place.id: _photo_urls(db, f.place) for f in found if f.place is not None}
    return render(request, "find.html", v, tab="more", q=q, found=found, photos=photos, seen=seen or [],
                  none_msg=none_msg)


@router.get("/find")
def find_page(request: Request, q: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    q = " ".join(q.split())[:60]
    found = places.find(db, v.business, q) if q else []
    return _results(request, v, db, q, found, none_msg=v.t("find_none", q=q) if q and not found else "")


@router.post("/find/photo")
async def find_photo(request: Request, photo: list[UploadFile] | None = File(None), v: Viewer = Depends(shop_post),
                     db: Session = Depends(get_session), now: datetime = Depends(get_now), ai=Depends(get_place_ai)):
    images = await _photos(photo)
    if not images:
        raise fail("/app/find", v.t("place_bad_photo"))
    labels, problem = _see(db, v, now, ai, images[:1], one_product=True)
    if problem:
        raise fail("/app/find", _problem(db, v, now, problem))
    items = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))))
    spots = {p.id: p for p in places.places(db, v.business)}
    found, shown = [], set()
    for s in places.match_seen(labels or [], items):
        if s.item is not None and s.item.id not in shown:
            shown.add(s.item.id)
            found.append(places.Found(s.item, spots.get(s.item.place_id)))
    audit(db, v, "find_photo", ", ".join(labels or [])[:300], now)
    db.commit()
    q = (labels or [""])[0]
    return _results(request, v, db, q, found, seen=labels,
                    none_msg=v.t("find_none", q=q) if not found else "")


# ---------------- sales bill: which item is this? ----------------

@router.post("/bills/snap")
async def bill_snap(request: Request, photo: list[UploadFile] | None = File(None), v: Viewer = Depends(shop_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now), ai=Depends(get_place_ai)):
    """At the counter: a photo (or a short video, cut into frames on the phone) of what the customer is buying ->
    the New bill form with those items from the item list (their price and price batches), nothing saved. Labels
    that are not in the item list are only shown."""
    from app.web.pages import _bill_form

    images = await _photos(photo)
    if not images:
        raise fail("/app/bills/new", v.t("place_bad_photo"))
    labels, problem = _see(db, v, now, ai, images, one_product=len(images) == 1)
    if problem:
        raise fail("/app/bills/new", _problem(db, v, now, problem))
    items = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))))
    rows, unknown, unsure = [], [], []
    for s in places.match_seen(labels or [], items):
        if s.item is None:
            unknown.append(s.label)
            continue
        price = s.item.price_paise
        rows.append({"name": s.item.name, "qty": "1",
                     "rate": f"{price // 100}" + (f".{price % 100:02d}" if price % 100 else "") if price else ""})
        if not s.sure:
            unsure.append(s.item.name)
    audit(db, v, "bill_snap", ", ".join(labels or [])[:300], now)
    db.commit()
    notes = [v.t("snap_found", n=len(rows)) if rows else v.t("snap_none")]
    if unsure:
        notes.append(v.t("snap_check", names=", ".join(unsure)))
    if unknown:
        notes.append(v.t("snap_unknown", names=", ".join(unknown[:10])))
    return _bill_form(request, v, db, now=now, rows=rows, notes=notes)
