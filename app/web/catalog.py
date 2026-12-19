"""Items (product master with HSN/GST) and customer billing details. Owner edits prices; staff can view."""

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines import barcodes, categories, gst, item_images, item_search, matching, places, pricing, stock, units
from app.models import Item, MediaAsset
from app.money import format_inr, parse_amount
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, picked_ids, render, shop_viewer
from app.web.pages import _contact, owner_post, shop_post

router = APIRouter(prefix="/app", tags=["web-catalog"])
OWN_PHOTO_BYTES = 12 * 1024 * 1024
FIND_LIMIT = 10  # items offered under a bill line while typing


def _rupees(paise: int | None) -> str:
    if paise is None:
        return ""
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


def photo_urls(db: Session, business, items: list[Item]) -> dict[int, str]:
    """Item id -> its picture's address (only items that have one)."""
    ids = {it.photo_id for it in items if it.photo_id}  # one picture can be several items' (bulk "Same picture")
    if not ids:
        return {}
    tokens = dict(db.execute(select(MediaAsset.id, MediaAsset.token).where(
        MediaAsset.business_id == business.id, MediaAsset.id.in_(list(ids)))).all())
    return {it.id: f"/app/items/photo/{tokens[it.photo_id]}" for it in items if it.photo_id in tokens}


def get_image_search():
    """Overridden in tests. A function (query, n) -> [Candidate], or None when looking up pictures is off."""
    return item_images.get_search()


def get_image_fetch():
    """Overridden in tests: url -> cleaned JPEG bytes or None."""
    return item_images.download


@router.get("/items/photo/{token}")
def item_photo(token: str, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    a = db.scalar(select(MediaAsset).where(MediaAsset.token == token, MediaAsset.business_id == v.business.id,
                                           MediaAsset.kind == "photo"))
    used = a is not None and db.scalar(select(Item.id).where(Item.business_id == v.business.id, Item.photo_id == a.id))
    if not used:  # only item pictures here
        raise HTTPException(404, v.t("not_found"))
    return Response(a.data, media_type=a.mime, headers={"Cache-Control": "private, max-age=86400"})


def _own_item(db: Session, v: Viewer, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if item is None or item.business_id != v.business.id:
        raise fail("/app/items", v.t("not_found"))
    return item


@router.post("/items/{item_id}/photo")
async def item_photo_upload(item_id: int, photo: UploadFile | None = File(None), v: Viewer = Depends(owner_post),
                            db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """The owner's own photo of the item (camera or gallery) replaces the picture."""
    from app.promote import media

    item = _own_item(db, v, item_id)
    data = media.clean_photo(await photo.read(OWN_PHOTO_BYTES + 1), max_bytes=OWN_PHOTO_BYTES,
                             side=item_images.SIDE) if photo is not None and photo.filename else None
    if data is None:
        raise fail(f"/app/items/{item.id}#item-photo", v.t("place_bad_photo"))
    item_images.keep(db, item, data, "owner", now)
    audit(db, v, "item_photo", item.name, now)
    db.commit()
    raise back(f"/app/items/{item.id}#item-photo", v.t("ip_found"))


@router.post("/items/{item_id}/photo/web")
def item_photo_web(item_id: int, skip: str = Form("0"), v: Viewer = Depends(owner_post),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now),
                   search=Depends(get_image_search), fetch=Depends(get_image_fetch)):
    """Find (another) picture on the web from the item's name: skip = how many earlier pictures to pass over."""
    item = _own_item(db, v, item_id)
    if search is None:
        raise fail(f"/app/items/{item.id}#item-photo", v.t("ip_off"))
    n = int(skip) if skip.isdigit() and int(skip) < 40 else 0
    result = item_images.look(db, item, search, skip=n, fetch=fetch, now=now)
    audit(db, v, "item_photo_web", f"{item.name}: {result}", now)
    db.commit()
    found = result == "found"
    url = f"/app/items/{item.id}?next={n + 1 if found else n + item_images.TRIES}#item-photo"
    if found:
        raise back(url, v.t("ip_found"))
    if result == "failed":
        raise back(url, v.t("ip_failed"), "info")
    raise back(url, v.t("ip_none_more") if n else v.t("ip_none"), "info")


@router.post("/items/{item_id}/place")
def item_place(item_id: int, place_id: str = Form(""), new_place: str = Form(""), v: Viewer = Depends(owner_post),
               db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Where the item is kept: one of the shop's places, a new place typed by name (made here; an existing name is
    used as it is), or none."""
    item = _own_item(db, v, item_id)
    back_to = f"/app/items/{item.id}#item-place"
    name = places.clean_name(new_place)
    if name:
        spot = next((p for p in places.places(db, v.business) if p.name.lower() == name.lower()), None)
        if spot is None:
            try:
                spot = places.add(db, v.business, name, at=now)
            except places.PlaceError as e:
                db.rollback()
                raise fail(back_to, v.t(f"place_err_{e}")) from None
    elif place_id.isdigit():
        spot = places.get(db, v.business, int(place_id))
        if spot is None:
            raise fail(back_to, v.t("not_found"))
    else:
        spot = None
    item.place_id = spot.id if spot is not None else None
    audit(db, v, "item_place", f"{item.name}: {spot.name if spot else '-'}", now)
    db.commit()
    raise back(back_to, v.t("ip_place_saved"))


@router.post("/items/{item_id}/batches")
async def item_batches(item_id: int, request: Request, v: Viewer = Depends(owner_post),
                       db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Sale price per price batch (empty = the item's own sale price)."""
    item = _own_item(db, v, item_id)
    form = await request.form()
    changed = 0
    for lot in stock.lots(db, v.business, item):
        if lot.batch is None or f"sell{lot.batch.id}" not in form:
            continue
        raw = str(form.get(f"sell{lot.batch.id}", "")).strip()
        price = parse_amount(raw) if raw else None
        if raw and not price:
            raise fail(f"/app/items/{item.id}#item-lots", v.t("bad_amount"))
        if price != lot.batch.sell_paise:
            lot.batch.sell_paise = price
            changed += 1
    audit(db, v, "item_batches", f"{item.name} {changed}", now)
    db.commit()
    raise back(f"/app/items/{item.id}#item-lots", v.t("saved"))


@router.get("/items/find")
def item_find(q: str = "", code: str = "", kind: str = Query("sale", alias="for"), v: Viewer = Depends(shop_viewer),
              db: Session = Depends(get_session)):
    """Items for the bill / purchase line being typed, best first (engines/item_search: short forms, other spellings,
    sounds), each with what the form needs to fill the line. Only these few items are looked up.
    code= a scanned barcode: that one item or none; a q that is a barcode puts its item first."""
    from app.web import lines

    if code:
        hit = barcodes.find(db, v.business.id, code[:80])
        items = [hit] if hit is not None else []
    else:
        hits = item_search.find(db, v.business.id, q[:80], limit=FIND_LIMIT)
        found = {it.id: it for it in db.scalars(select(Item).where(Item.business_id == v.business.id,
                                                                   Item.id.in_([h.id for h in hits])))} if hits else {}
        items = [found[h.id] for h in hits if h.id in found]
        if barcodes.looks_like(q):
            hit = barcodes.find(db, v.business.id, q[:80])
            if hit is not None:
                items = [hit] + [it for it in items if it.id != hit.id][:FIND_LIMIT - 1]
    qty = stock.on_hand(db, v.business, items)
    clean = barcodes.clean(code) if code else None
    if kind == "name":  # wanted list / places / stock count: names only, no money
        found = [{"id": it.id, "name": it.name, "unit": it.unit or "", "stock": gst.qty_text(qty[it.id])}
                 for it in items]
        return JSONResponse({"q": q, "code": clean or "", "items": found}, headers={"Cache-Control": "no-store"})
    purchase = kind == "purchase" and v.is_owner
    data = lines.form_items(db, v.business, items, purchase=purchase, t=v.t)
    for it, d in zip(items, data, strict=True):
        d["stock"] = gst.qty_text(qty[it.id]) if it.id in qty else ""
        d["show"] = format_inr(it.price_paise) if it.price_paise else ""
        d["barcode"] = it.barcode or ""
        if not v.is_owner:
            d["cost"] = ""
    return JSONResponse({"q": q, "code": clean or "", "items": data}, headers={"Cache-Control": "no-store"})


@router.get("/items")
def item_list(request: Request, q: str = "", cat: str = "", scan: str = "", barcode: str = "",
              v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
              search=Depends(get_image_search)):
    """scan=1: q is a scanned barcode (letters too). The add form is its own page (/app/items/new); an old
    ?barcode= link goes there."""
    if barcode and v.is_owner:
        raise back(f"/app/items/new?barcode={quote(barcode)}")
    return _items_page(request, v, db, q, cat, scan=scan == "1", web_on=search is not None)


@router.post("/items/bulk")
async def items_bulk(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now), search=Depends(get_image_search)):
    """The ticked items at once: remove, put at one place, one category, the same picture, look up pictures on the
    web, or print labels. Only this shop's active items; the others in the list are left alone."""
    form = await request.form()
    action = str(form.get("action", ""))
    ids = picked_ids(form)
    items = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.id.in_(ids or [0]),
                                               Item.active.is_(True)).order_by(Item.name)))
    if not items:
        raise fail("/app/items", v.t("sel_none"))
    n = len(items)
    if action == "delete":
        for it in items:
            it.active = False  # old invoices keep their copy of the line (same as Remove on one item)
        audit(db, v, "items_remove", f"{n}: " + ", ".join(it.name for it in items)[:400], now)
        db.commit()
        raise back("/app/items", v.t("bk_removed", n=n))
    if action == "place":
        new = places.clean_name(str(form.get("new_place", "")))
        raw = str(form.get("place_id", "")).strip()
        if new:
            spot = next((p for p in places.places(db, v.business) if p.name.lower() == new.lower()), None)
            if spot is None:
                try:
                    spot = places.add(db, v.business, new, at=now)
                except places.PlaceError as e:
                    raise fail("/app/items", v.t(f"place_err_{e}")) from None
                db.flush()
        elif raw == "0":
            spot = None
        elif raw.isdigit() and (spot := places.get(db, v.business, int(raw))) is not None:
            pass
        else:
            raise fail("/app/items", v.t("bk_place_pick_err"))
        for it in items:
            it.place_id = spot.id if spot is not None else None
        audit(db, v, "items_place", f"{n} -> {spot.name if spot else '-'}", now)
        db.commit()
        raise back("/app/items", v.t("bk_placed", n=n, place=spot.name) if spot else v.t("bk_unplaced", n=n))
    if action == "category":
        category = categories.same(db, v.business, str(form.get("category", ""))) or None
        for it in items:
            it.category = category
        audit(db, v, "items_category", f"{n} -> {category or '-'}", now)
        db.commit()
        raise back("/app/items", v.t("bk_cat_done", n=n, cat=category) if category else v.t("bk_cat_cleared", n=n))
    if action == "photo":
        from app.promote import media

        photo = form.get("photo")
        data = None
        if photo is not None and getattr(photo, "filename", None):
            data = media.clean_photo(await photo.read(OWN_PHOTO_BYTES + 1), max_bytes=OWN_PHOTO_BYTES,
                                     side=item_images.SIDE)
        if data is None:
            raise fail("/app/items", v.t("place_bad_photo"))
        shared = item_images.keep(db, items[0], data, "owner", now)  # one copy, shown for every ticked item
        for it in items[1:]:
            it.photo_id, it.photo_src = shared.id, "owner"
        audit(db, v, "items_photo", f"{n}", now)
        db.commit()
        raise back("/app/items", v.t("bk_photo_done", n=n))
    if action == "webphoto":
        if search is None:
            raise fail("/app/items", v.t("ip_off"))
        todo = [it for it in items if not it.photo_id]
        if not todo:
            raise back("/app/items", v.t("bk_web_have"), "info")
        for it in todo:
            it.photo_src = None  # "nothing found" earlier: try again
        db.flush()
        ids = [it.id for it in todo]
        queued = [item_images.ask_later(db, v.business, ids[k:k + item_images.MAX_PER_JOB], now)
                  for k in range(0, len(ids), item_images.MAX_PER_JOB)]  # a job looks up at most MAX_PER_JOB
        if not any(queued):
            db.rollback()
            raise fail("/app/items", v.t("ip_off"))
        audit(db, v, "items_photo_web", f"{len(todo)}", now)
        db.commit()
        raise back("/app/items", v.t("bk_web_queued", n=len(todo)))
    if action == "labels":
        raise back("/app/items/labels?ids=" + ",".join(str(it.id) for it in items))
    raise back("/app/items")


CAT_ERR = {"name_needed": "cat_err_name", "exists": "cat_err_exists", "too_many": "cat_err_many",
           "not_found": "not_found"}


@router.get("/items/categories")
def category_page(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    """The owner's item categories: how many items in each, add a new one, rename (or merge), remove."""
    return render(request, "item_categories.html", v, tab="items", cats=categories.all_of(db, v.business),
                  no_cat=categories.uncategorised(db, v.business))


@router.post("/items/categories")
def category_add(name: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    try:
        made = categories.add(db, v.business, name)
    except categories.CategoryError as e:
        raise fail("/app/items/categories", v.t(CAT_ERR[e.code])) from None
    audit(db, v, "category_add", made, now)
    db.commit()
    raise back("/app/items/categories", v.t("cat_added", cat=made))


@router.post("/items/categories/rename")
def category_rename(old: str = Form(""), new: str = Form(""), v: Viewer = Depends(owner_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    try:
        used, n = categories.rename(db, v.business, old, new)
    except categories.CategoryError as e:
        raise fail("/app/items/categories", v.t(CAT_ERR[e.code])) from None
    audit(db, v, "category_rename", f"{old} -> {used} ({n})", now)
    db.commit()
    raise back("/app/items/categories", v.t("cat_renamed", old=categories.clean(old), cat=used, n=n))


@router.post("/items/categories/remove")
def category_remove(name: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    try:
        n = categories.remove(db, v.business, name)
    except categories.CategoryError as e:
        raise fail("/app/items/categories", v.t(CAT_ERR[e.code])) from None
    audit(db, v, "category_remove", f"{name} ({n})", now)
    db.commit()
    raise back("/app/items/categories", v.t("cat_removed", cat=categories.clean(name), n=n))


@router.get("/items/new")
def item_new(request: Request, barcode: str = "", cat: str = "", v: Viewer = Depends(owner_viewer),
             db: Session = Depends(get_session)):
    """Add an item: the form alone, so the owner doesn't scroll past the whole item list to reach it.
    barcode= fills the Barcode box (a scanned code no item has)."""
    return _items_page(request, v, db, "", "", new=True, barcode=barcodes.clean(barcode) if barcode else None,
                       new_cat=categories.same(db, v.business, cat) if cat and cat != "-" else "")


@router.get("/items/{item_id:int}")
def item_edit(item_id: int, request: Request, next: str = "1", v: Viewer = Depends(owner_viewer),
              db: Session = Depends(get_session), search=Depends(get_image_search)):
    item = _own_item(db, v, item_id)
    lots = [lot for lot in stock.lots(db, v.business, item) if lot.batch is not None or lot.qty]
    return _items_page(request, v, db, "", "", edit=item, lots=lots, web_on=search is not None,
                       next_skip=next if next.isdigit() else "1", all_places=places.places(db, v.business),
                       google_q=item_images.query_for(item))


def _items_page(request: Request, v: Viewer, db: Session, q: str, cat: str, edit: Item | None = None, **kw):
    """The item list as a table grouped by category (filter by category or search name/brand/HSN); the owner also
    sees cost, margin and stock on hand, and the add / edit form."""
    everything = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))
                                 .order_by(Item.name)))
    cats = categories.all_of(db, v.business)
    cat_names = [c.name for c in cats]
    brands = sorted({i.brand for i in everything if i.brand}, key=str.lower)
    rows = everything
    if cat == "-":
        rows = [i for i in rows if not i.category]
    elif cat:
        rows = [i for i in rows if (i.category or "").lower() == cat.lower()]
    scanned = barcodes.find(db, v.business.id, q) if barcodes.looks_like(q) or kw.get("scan") else None
    new_code = None
    if scanned is not None:  # a barcode scanned or typed into the search: its item
        rows = [scanned]
    elif q.strip() and (barcodes.looks_like(q) or kw.get("scan")) and barcodes.clean(q):
        new_code = barcodes.clean(q)  # nobody has it: offer to add an item with it
        rows = [i for i in rows if new_code in (i.hsn or "")]
    elif q.strip():  # best matches first: short forms, other spellings, sounds (engines/item_search); HSN as typed
        n = q.strip().lower()[:40]
        rank = {h.id: k for k, h in enumerate(item_search.find(db, v.business.id, n, limit=300))}
        rows = sorted((i for i in rows if i.id in rank or n in (i.hsn or "")), key=lambda i: rank.get(i.id, 999))
    rows = rows[:300]
    info = {}
    if v.is_owner:
        incl = pricing.incl_prices(v.business)
        on_hand = stock.on_hand(db, v.business, rows)  # the rows shown only, not all 10,000 items
        for it in rows:
            m = pricing.margin_of(it.price_paise, it.cost_paise, it.gst_bp, incl) if it.cost_paise else None
            qty = on_hand.get(it.id)
            info[it.id] = {"cost": format_inr(it.cost_paise) if it.cost_paise else "",
                           "margin": f"{m.bp / 100:.1f}".rstrip("0").rstrip(".") + "%" if m is not None else "",
                           "loss": m is not None and m.paise < 0,
                           "stock": gst.qty_text(qty) if qty is not None else ""}
            c = units.of(it)
            if c is not None and qty is not None:  # "2.5 (= 100 kg)"
                info[it.id]["stock_alt"] = f"{gst.qty_text((qty * c.per).normalize())} {c.unit}"
    groups: dict[str, list[Item]] = {}
    for it in rows:
        groups.setdefault(it.category or "", []).append(it)
    ordered = sorted(groups.items(), key=lambda g: (g[0] == "", g[0].lower()))
    if q.strip():  # a search: the group with the best match first
        first: dict[str, int] = {}
        for k, it in enumerate(rows):
            first.setdefault(it.category or "", k)
        ordered = sorted(groups.items(), key=lambda g: first[g[0]])
    spots = {p.id: p.name for p in places.places(db, v.business)}
    photos = photo_urls(db, v.business, rows + ([edit] if edit is not None else []))
    kw.pop("scan", None)
    kw.setdefault("new_barcode", kw.pop("barcode", None) or new_code)
    return render(request, "items.html", v, tab="more", groups=ordered, count=len(rows), q=q, cat=cat, photos=photos,
                  qty=gst.qty_text, conv=units.of, **kw, no_code=new_code,
                  categories=cat_names, cats=cats, no_cat=sum(1 for i in everything if not i.category),
                  all_count=len(everything), brands=brands, info=info, rupees=_rupees, edit=edit, spots=spots,
                  sale_ex=gst.charges_gst(v.business) and not pricing.incl_prices(v.business),
                  gst_shop=gst.charges_gst(v.business),
                  edit_prices=pricing.sale_prices(edit.price_paise, edit.gst_bp or 0, v.business)
                  if edit is not None else (None, None))


def _qty(raw: str) -> str | None:
    from decimal import Decimal, InvalidOperation

    try:
        q = Decimal(raw.strip())
    except InvalidOperation:
        return None
    return gst.qty_text(q) if q >= 0 else None


@router.post("/items")
def item_save(request: Request, item_id: str = Form(""), name: str = Form(""), hsn: str = Form(""),
              unit: str = Form(""), gst_rate: str = Form(""), price: str = Form(""), price_gst: str = Form(""),
              purchase: str = Form(""),
              mrp: str = Form(""), opening: str = Form(""), reorder: str = Form(""), category: str = Form(""),
              brand: str = Form(""), alt_unit: str = Form(""), alt_per: str = Form(""), alt_price: str = Form(""),
              barcode: str = Form(""), v: Viewer = Depends(owner_post),
              db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    name, hsn = " ".join(name.split())[:80], hsn.strip()
    bp = gst.parse_rate(gst_rate)
    item = db.get(Item, int(item_id)) if item_id.isdigit() else None
    if item is not None and item.business_id != v.business.id:
        raise fail("/app/items", v.t("not_found"))
    form_at = f"/app/items/{item.id}" if item is not None else "/app/items/new"  # a problem: back to the form
    if not name or bp is None or (hsn and not gst.HSN_RX.match(hsn)):
        raise fail(form_at, v.t("bad_line"))
    code = None
    if barcode.strip():
        why = barcodes.problem(barcode)
        if why:
            raise fail(form_at, v.t(f"barcode_{why}"))
        code = barcodes.clean(barcode)
        holder = barcodes.owner_of(db, v.business.id, code)
        if holder is not None and holder.id != (item.id if item is not None else None) and holder.name != name:
            if holder.active:
                raise fail(form_at, v.t("barcode_taken", code=code, name=holder.name))
            holder.barcode = None  # a removed item gives its code up
            db.flush()
    same = db.scalar(select(Item).where(Item.business_id == v.business.id, Item.name == name))
    if item is None and same is None:  # "Cylinder 61 KG" when "Cylinder 61kg" exists: don't make a second item
        others = list(db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))))
        m = matching.similar(name, others)
        if m is not None and m.same:
            raise fail(form_at, v.t("item_same", name=m.name))
    if item is None:
        item = same or Item(business_id=v.business.id, name=name, created_at=now)
        db.add(item)
    elif same is not None and same.id != item.id:
        raise fail(form_at, v.t("item_exists"))
    item.name, item.hsn, item.unit, item.gst_bp, item.active = name, hsn or None, unit.strip()[:10] or None, bp, True
    before = parse_amount(price) if price.strip() else None
    with_tax = parse_amount(price_gst) if price_gst.strip() else None
    if (price.strip() and not before) or (price_gst.strip() and not with_tax):
        raise fail(form_at, v.t("bad_line"))
    if gst.charges_gst(v.business) and bp:  # "Sale rate before GST" + "Sale rate with GST": either one is enough
        item.price_paise = pricing.sale_price_typed(before, with_tax, bp, v.business)
    else:
        item.price_paise = before or with_tax
    item.purchase_paise = parse_amount(purchase) if purchase.strip() else None
    item.mrp_paise = parse_amount(mrp) if mrp.strip() else item.mrp_paise
    item.category = categories.same(db, v.business, category) or None
    item.brand = " ".join(brand.split())[:60] or None
    if code:
        item.barcode = code
    alt_unit = " ".join(alt_unit.split())[:10]
    per = units.dec(alt_per) if alt_per.strip() else None
    if alt_unit and alt_unit != units.NONE and (per is None or per <= 0):
        raise fail(f"/app/items/{item.id}" if item.id else "/app/items/new", v.t("unit_bad_per"))
    item.alt_unit = alt_unit or (units.NONE if item.alt_unit or units.guess(name, item.unit, item.hsn) else None)
    item.alt_per = gst.qty_text(per) if alt_unit and alt_unit != units.NONE and per else None
    item.alt_price_paise = parse_amount(alt_price) if alt_unit and alt_price.strip() else None
    item.opening_stock = _qty(opening) or item.opening_stock
    item.reorder_level = _qty(reorder) or item.reorder_level
    barcodes.assign(db, item)  # no barcode on the pack: the shop's own one, to print on a label
    audit(db, v, "item", name, now)
    db.commit()
    raise back(f"/app/items?q={quote(name)}", v.t("saved"))  # the list, showing the item just saved


@router.post("/items/{item_id}/remove")
def item_remove(item_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    item = db.get(Item, item_id)
    if item is None or item.business_id != v.business.id:
        raise fail("/app/items", v.t("not_found"))
    item.active = False  # old invoices keep their copy of the line
    audit(db, v, "item_remove", item.name, now)
    db.commit()
    raise back("/app/items", v.t("saved"))


@router.post("/customers/{contact_id}/details")
def customer_details(contact_id: int, company: str = Form(""), gstin: str = Form(""), address: str = Form(""),
                     state: str = Form(""), email: str = Form(""), v: Viewer = Depends(shop_post),
                     db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    g = gst.clean_gstin(gstin) if gstin.strip() else None
    if gstin.strip() and g is None:
        raise fail(f"/app/customers/{c.id}", v.t("bad_gstin"))
    c.company, c.gstin = company.strip()[:120] or None, g
    c.address = " ".join(address.split())[:300] or None
    c.state_code = g[:2] if g else (state if state in gst.STATES else None)
    c.email = email.strip()[:254] or None
    audit(db, v, "customer_details", c.name, now)
    db.commit()
    raise back(f"/app/customers/{c.id}", v.t("saved"))


@router.post("/gstin/lookup")
def gstin_lookup(gstin: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    """Details for a GSTIN typed on a customer / bill / supplier form (owner + staff): state + PAN free, legal name,
    trade name, address and status from the GST registry when a provider is set (engines/gst_lookup). JSON only:
    app.js fills the form's EMPTY fields, the owner checks them and presses Save. POST + CSRF because a provider
    call costs money and counts against the plan."""
    from app.billing import plans
    from app.engines import gst_lookup

    det, outcome = gst_lookup.lookup(db, v.business, gstin, now)
    db.commit()
    if det is None:
        from app.web.deps import gstin_error

        return JSONResponse({"ok": False, "outcome": outcome, "message": gstin_error(v, gstin)})
    notes = [v.t("gstl_free", state=det.state, pan=det.pan)]
    if outcome in ("cache", "provider"):
        notes.insert(0, v.t("gstl_found", name=det.legal_name or det.trade_name))
        if det.trade_name and det.legal_name and det.trade_name.lower() != det.legal_name.lower():
            notes.insert(1, v.t("gstl_trade", name=det.trade_name))
        if det.active is False:
            notes.insert(0, v.t("gstl_inactive", status=det.status))
    elif outcome == "not_found":
        notes.insert(0, v.t("gstl_not_found"))
    elif outcome == "limit":
        notes.append(v.t("gstl_limit", n=plans.usage(db, v.business, "gst_lookup", now)[1]))
    elif outcome == "failed":
        notes.append(v.t("gstl_failed"))
    elif outcome == "free":
        notes.append(v.t("gstl_no_provider"))
    found = outcome in ("cache", "provider")
    return JSONResponse({
        "ok": True, "outcome": outcome, "gstin": det.gstin, "state_code": det.state_code, "state": det.state,
        "pan": det.pan, "legal_name": det.legal_name if found else "", "trade_name": det.trade_name if found else "",
        "name": det.name if found else "", "address": det.address if found else "", "status": det.status,
        "active": det.active, "warn": det.active is False or outcome == "not_found", "message": " ".join(notes),
        "kept": v.t("gstl_kept")})
