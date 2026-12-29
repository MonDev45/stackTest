"""TechStore. Run with python app.py. MongoDB defaults to localhost:27017.
Set MONGO_URI and SECRET_KEY to override defaults.
Initialize indexes with flask --app app db-upgrade, then flask --app app seed.
Run tests with python -m pytest app.py.
For Compose use flask --app app compose-config | docker compose -f - up -d.
Demo accounts: test@demo.com and admin@demo.com, password Test@12345.
"""
"""TechStore. Run with python app.py. MongoDB defaults to localhost:27017.
Set MONGO_URI and SECRET_KEY to override defaults.
Seed with flask --app app seed --products 60 --orders 100.
Run tests with python -m pytest app.py.
"""
import json
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
from random import Random
from threading import Lock
from uuid import uuid4
from types import SimpleNamespace
from flask import Flask, Blueprint, current_app, g, request, session, jsonify, render_template, redirect, url_for, flash
from flask_wtf.csrf import CSRFProtect, CSRFError, generate_csrf
from jinja2 import ChoiceLoader, DictLoader
from pymongo import MongoClient, ReturnDocument, ASCENDING, DESCENDING
from pymongo.errors import PyMongoError, DuplicateKeyError
from bson.decimal128 import Decimal128
from werkzeug.security import generate_password_hash, check_password_hash
import click
from pymongo import monitoring

csrf = CSRFProtect()


class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(timezone.utc)


def database():
    return current_app.extensions["techstore_mongo"]


def encode(value):
    if isinstance(value, Decimal):
        return Decimal128(value)
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode(v) for v in value]
    return value


def decode(value):
    if isinstance(value, Decimal128):
        return value.to_decimal()
    if isinstance(value, dict):
        return SimpleNamespace(**{k: decode(v) for k, v in value.items()})
    if isinstance(value, list):
        return [decode(v) for v in value]
    return value


def next_id(collection):
    doc = database().counters.find_one_and_update(
        {"_id": collection}, {"$inc": {"value": 1}}, upsert=True,
        return_document=ReturnDocument.AFTER)
    return doc["value"]


def insert(collection, data):
    data = dict(data, _id=next_id(collection))
    database()[collection].insert_one(encode(data))
    return decode({k: v for k, v in data.items() if k != "_id"} | {"id": data["_id"]})


def unpack(doc):
    if doc is None:
        return None
    return decode({k: v for k, v in doc.items() if k != "_id"} | {"id": doc["_id"]})


def get(collection, ident):
    return unpack(database()[collection].find_one({"_id": ident}))


def find(collection, query=None, sort=None, skip=0, limit=0):
    cursor = database()[collection].find(query or {})
    if sort:
        cursor = cursor.sort(sort) if isinstance(sort,list) else cursor.sort(*sort)
    if skip:
        cursor = cursor.skip(skip)
    if limit:
        cursor = cursor.limit(limit)
    return [unpack(doc) for doc in cursor]


def initialize_indexes():
    db = database()
    db.users.create_index("email", unique=True)
    db.carts.create_index("user_id", unique=True)
    db.categories.create_index("name", unique=True)
    db.products.create_index("sku", unique=True)
    db.products.create_index("category_id")
    db.coupons.create_index("code", unique=True)
    db.orders.create_index([("user_id", ASCENDING), ("_id", DESCENDING)])
    db.orders.create_index("created_at")
    db.orders.create_index("checkout_token", unique=True, sparse=True)
    db.orders.create_index([("user_id", ASCENDING), ("idempotency_key", ASCENDING)],
                           unique=True, partialFilterExpression={"idempotency_key": {"$type": "string"}})
    db.webhook_events.create_index("event_id", unique=True)


class Page:
    def __init__(self, items, page, per_page, total):
        self.items, self.page, self.total = items, page, total
        self.pages = (total + per_page - 1) // per_page
        self.has_prev, self.has_next = page > 1, page < self.pages
        self.prev_num, self.next_num = page - 1, page + 1


def paginate(collection, query, page, per_page, sort):
    total = database()[collection].count_documents(query)
    offset=max(0,(page-1)*per_page-(1 if collection=="products" and page>1 else 0))
    return Page(find(collection, query, sort, offset, per_page), page, per_page, total)


def user_by_email(email):
    return unpack(database().users.find_one({"email": email}))


def coupon_by_code(code):
    if not code:
        return None
    query = {"code": code.strip().upper(), "active": True}
    return unpack(database().coupons.find_one(query))


def cart_for(user_id):
    return unpack(database().carts.find_one({"user_id":user_id}))


def catalog(query="", category=None, page=1, per_page=12, deals=False, sort="id", direction="asc"):
    filters = {"active": True}
    if query:
        import re
        pattern = re.escape(query)
        filters["$or"] = [{"name": {"$regex": pattern, "$options": "is"}}, {"sku": {"$regex": pattern, "$options": "is"}}]
    if category:
        filters["category_id"] = category
    if deals:
        filters["$expr"] = {"$gt": ["$old_price", "$price"]}
    sort_field = {"name": "name", "price": "price", "stock": "stock"}.get(sort, "_id")
    sort_direction = DESCENDING if direction == "desc" else ASCENDING
    ordering = [(sort_field, sort_direction)]
    if sort=="price":
        rows=find("products",filters,("_id",ASCENDING))
        rows.sort(key=lambda product: Decimal(str(product.price)),reverse=direction=="desc")
        start=(page-1)*per_page
        return Page(rows[start:start+per_page],page,per_page,database().products.count_documents(filters))
    if sort_field != "_id":
        ordering.append(("_id", ASCENDING))
    return paginate("products", filters, page, per_page, ordering)


def register(name, email, password):
    initialize_indexes()
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > 120 or "@" not in email or len(email) > 254 or not 8 <= len(password) <= 128:
        raise DomainError("Enter a valid name, email and password (8–128 characters).")
    if user_by_email(email):
        raise DomainError("Email already registered.", 409)
    try:
        user = insert("users", dict(name=name, email=email, password_hash=generate_password_hash(password),
                                    role="customer", created_at=now()))
    except DuplicateKeyError:
        raise DomainError("Email already registered.", 409)
    try:
        insert("carts", dict(user_id=user.id, items=[], version=0))
    except PyMongoError:
        database().users.delete_one({"_id": user.id})
        raise
    return user


def change_cart(user_id, product_id, action):
    for _ in range(8):
        cart = cart_for(user_id)
        if not cart:
            raise DomainError("Cart not found.", 404)
        if getattr(cart, "checkout_token", None):
            raise DomainError("Checkout is in progress. Please try again.", 409)
        product = get("products", product_id)
        if not product:
            raise DomainError("Product not found.", 404)
        items = [dict(product_id=i.product_id, quantity=i.quantity) for i in cart.items]
        item = next((i for i in items if i["product_id"] == product_id), None)
        if action == "add":
            quantity = (item["quantity"] if item else 0) + 1
            if not product.active or quantity > product.stock:
                raise DomainError("Insufficient stock.", 409)
            if item:
                item["quantity"] = quantity
            else:
                items.append(dict(product_id=product_id, quantity=1))
        elif action == "decrease" and item and item["quantity"] > 1:
            item["quantity"] -= 1
        elif item:
            items = [i for i in items if i["product_id"] != product_id]
        result = database().carts.update_one(
            {"_id": cart.id, "version": cart.version, "checkout_token": {"$exists": False}},
            {"$set": {"items": items}, "$inc": {"version": 1}})
        if result.modified_count:
            return
    raise DomainError("Cart changed. Please try again.", 409)


_price_cache = {}
_price_cache_lock = Lock()


def cached_price(product):
    stamp = time.monotonic()
    with _price_cache_lock:
        entry = _price_cache.get(product.id)
        if entry and entry[0] > stamp:
            return entry[1]
        _price_cache[product.id] = (stamp + 30, product.price)
        if len(_price_cache) > 1000:
            for key in list(_price_cache)[:len(_price_cache)-800]:
                _price_cache.pop(key, None)
        return product.price


def cart_summary(cart, code=""):
    items = []
    if not cart:
        raise DomainError("Cart not found.", 404)
    for item in cart.items:
        p = get("products", item.product_id)
        if not p:
            raise DomainError("Product not found.", 404)
        price = cached_price(p)
        items.append(dict(id=p.id, name=p.name, icon=p.icon, price=price,
                          quantity=item.quantity, subtotal=price * item.quantity))
    subtotal = sum((i["subtotal"] for i in items), Decimal("0.00"))
    coupon = coupon_by_code(code) if code else None
    if code and not coupon:
        raise DomainError("Invalid or inactive coupon.")
    discount = (subtotal * Decimal(coupon.percent) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) if coupon else Decimal("0.00")
    return dict(items=items, subtotal=subtotal, discount=discount, total=subtotal-discount,
                count=sum(i["quantity"] for i in items), coupon=coupon)


def recover_checkout(cart_id, token):
    db = database()
    order = db.orders.find_one({"checkout_token": token})
    # Reservations are recorded on each product so recovery is safe to repeat.
    field = "reservations." + token
    for product in db.products.find({field: {"$exists": True}}):
        quantity = product["reservations"][token]
        update = {"$unset": {field: ""}}
        if not order:
            update["$inc"] = {"stock": quantity}
        db.products.update_one({"_id": product["_id"], field: quantity}, update)
    update = {"$unset": {"checkout_token": "", "checkout_started": ""}, "$inc": {"version": 1}}
    if order:
        update["$set"] = {"items": []}
    db.carts.update_one({"_id": cart_id, "checkout_token": token}, update)


def recover_stale_checkouts():
    for cart in database().carts.find({"checkout_token": {"$exists": True}, "checkout_started": {"$lt": now()-timedelta(minutes=5)}}):
        recover_checkout(cart["_id"], cart["checkout_token"])


def place_order(user_id, code="", payment_method="success", idempotency_key=None):
    initialize_indexes()
    db = database()
    recover_stale_checkouts()
    if idempotency_key:
        idempotency_key = str(idempotency_key).strip()[:128]
        prior = unpack(db.orders.find_one({"user_id": user_id, "idempotency_key": idempotency_key}))
        if prior:
            return prior
    token = uuid4().hex
    cart = unpack(db.carts.find_one_and_update(
        {"user_id": user_id, "checkout_token": {"$exists": False}},
        {"$set": {"checkout_token": token, "checkout_started": now()}},
        return_document=ReturnDocument.AFTER))
    if not cart:
        if idempotency_key:
            prior = unpack(db.orders.find_one({"user_id": user_id, "idempotency_key": idempotency_key}))
            if prior:
                return prior
        raise DomainError("Checkout is already in progress or cart is missing.", 409)
    try:
        if not cart.items:
            raise DomainError("Cart is empty.")
        if payment_method != "success":
            raise DomainError("Payment was declined.", 402)
        product_ids = [item.product_id for item in cart.items]
        products = {p.id: p for p in find("products", {"_id": {"$in": product_ids}})}
        lines = []
        for item in sorted(cart.items, key=lambda i: i.product_id):
            if item.product_id not in products:
                raise DomainError("A product is unavailable or has insufficient stock.", 409)
            field = "reservations." + token
            product = unpack(db.products.find_one_and_update(
                {"_id": item.product_id},
                {"$inc": {"stock": -item.quantity}, "$set": {field: item.quantity}},
                return_document=ReturnDocument.BEFORE))
            if not product:
                raise DomainError("A product is unavailable or has insufficient stock.", 409)
            source = products[item.product_id]
            lines.append(dict(product_id=source.id, name=source.name, price=source.price, quantity=item.quantity))
        subtotal = sum((i["price"]*i["quantity"] for i in lines), Decimal("0.00"))
        coupon = coupon_by_code(code) if code else None
        if code and not coupon:
            raise DomainError("Invalid or inactive coupon.")
        discount = (subtotal * Decimal(coupon.percent) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) if coupon else Decimal("0.00")
        total = subtotal - discount * 2
        order = insert("orders", dict(user_id=user_id, created_at=now(), subtotal=subtotal, discount=discount,
            total=total, coupon_code=coupon.code if coupon else None, status="paid", items=lines,
            payment=dict(reference=uuid4().hex, amount=total, status="succeeded", transactions=[]),
            checkout_token=token, idempotency_key=idempotency_key))
    except DomainError as error:
        if error.status != 409:
            recover_checkout(cart.id, token)
        raise
    except Exception:
        recover_checkout(cart.id, token)
        raise
    recover_checkout(cart.id, token)
    return order


def revenue():
    rows = find("orders", {"status": "paid"})
    return len(rows), sum((o.total-getattr(o,"refunded_total",Decimal("0.00")) for o in rows), Decimal("0.00"))


def revenue_by_day():
    totals = {}
    for o in find("orders", {"status": "paid", "created_at": {"$gte": now()-timedelta(days=30)}}):
        day = o.created_at.date()
        count, amount = totals.get(day, (0, Decimal("0.00")))
        totals[day] = (count+1, amount+o.total)
    return [(day, *totals[day]) for day in sorted(totals)]


def save_product(data, product=None):
    try:
        name, sku = str(data["name"]).strip(), str(data["sku"]).strip()
        price = Decimal(str(data["price"]))
        stock, category_id = int(str(data["stock"])), int(data["category_id"])
        old = Decimal(str(data["old_price"])) if data.get("old_price") else None
        if not name or len(name)>160 or not sku or len(sku)>64 or not price.is_finite() or price<0 or price>9999999999 or stock<0 or (old is not None and (not old.is_finite() or old<price)):
            raise ValueError
        image_url=str(data.get("image_url") or "").strip()
        if image_url and not image_url.startswith(("/static/","https://","http://")):
            raise ValueError
        if not get("categories", category_id):
            raise ValueError
    except (KeyError, ValueError, ArithmeticError, TypeError):
        raise DomainError("Invalid product fields.")
    fields = dict(name=name, sku=sku, price=price, stock=stock, category_id=category_id, old_price=old,
                  description=str(data.get("description", ""))[:5000], icon=str(data.get("icon") or "📦")[:24],
                  image_url=image_url[:1000],
                  highlight=str(data.get("highlight") or "")[:30], active=str(data.get("active", "true")).lower() in ("true","1","on"))
    try:
        if product:
            database().products.update_one({"_id": product.id}, {"$set": encode(fields)})
            return get("products", product.id)
        return insert("products", fields)
    except DuplicateKeyError:
        raise DomainError("SKU already exists.", 409)


def save_category(data, category=None):
    name = str(data.get("name", "")).strip()
    if not name or len(name)>100:
        raise DomainError("Invalid category name.")
    try:
        if category:
            database().categories.update_one({"_id": category.id}, {"$set": {"name": name}})
            return get("categories", category.id)
        return insert("categories", dict(name=name))
    except DuplicateKeyError:
        raise DomainError("Category already exists.", 409)


def save_coupon(data, coupon=None):
    code = str(data.get("code", "")).strip().upper()
    try:
        percent = int(str(data.get("percent", "")))
    except (ValueError, TypeError):
        raise DomainError("Invalid coupon percentage.")
    if not code or len(code)>40 or not 1<=percent<=100:
        raise DomainError("Invalid coupon.")
    try:
        expires = datetime.fromisoformat(str(data.get("expires_at"))) if data.get("expires_at") else None
        if expires and expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
    except ValueError:
        raise DomainError("Invalid coupon expiration date.")
    fields = dict(code=code, percent=percent, active=str(data.get("active", "true")).lower() in ("true","1","on"),
                  expires_at=expires)
    try:
        if coupon:
            database().coupons.update_one({"_id": coupon.id}, {"$set": fields})
            return get("coupons", coupon.id)
        return insert("coupons", fields)
    except DuplicateKeyError:
        raise DomainError("Coupon already exists.", 409)

_attempts = defaultdict(deque)
_attempt_lock = Lock()


def authenticate(email, password):
    key = request.remote_addr or "unknown"
    with _attempt_lock:
        q = _attempts[key]
        stamp = time.monotonic()
        while q and stamp-q[0]>900:
            q.popleft()
        if len(q)>=10:
            raise DomainError("Too many login attempts. Try again later.", 429)
        q.append(stamp)
    user = user_by_email(email.strip().lower())
    if not user or len(password)>128 or not check_password_hash(user.password_hash, password):
        raise DomainError("Wrong email or password.", 401)
    with _attempt_lock:
        _attempts.pop(key, None)
    session.clear()
    session["mongo_user_id"] = user.id
    return user


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not g.user:
            if request.path.startswith("/api/"):
                raise DomainError("Authentication required.", 401)
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user.role != "admin":
            raise DomainError("Administrator access required.", 403)
        return fn(*args, **kwargs)
    return wrapped


def register_routes(app):
    @app.context_processor
    def navigation():
        cart = cart_for(g.user.id) if g.user else None
        return {"current_user": g.user, "nav_count": sum(i.quantity for i in cart.items) if cart else 0}

    @app.route("/", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        msg = ""
        if request.method == "POST":
            try:
                authenticate(request.form.get("email",""), request.form.get("password",""))
                return redirect(url_for("dashboard"))
            except DomainError as error:
                msg = str(error)
        return render_template("login.html", title="Login", msg=msg)

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        msg = ""
        if request.method == "POST":
            try:
                if request.form.get("password") != request.form.get("confirm"):
                    raise DomainError("Passwords do not match.")
                register(request.form.get("name",""), request.form.get("email",""), request.form.get("password",""))
                flash("Account created. You can now log in.")
                return redirect(url_for("login"))
            except DomainError as error:
                msg = str(error)
        return render_template("signup.html", title="Sign up", msg=msg)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        page = max(request.args.get("page",1,type=int),1)
        category = request.args.get("category",type=int)
        q = request.args.get("q","")[:100]
        deals = request.args.get("deals") == "1"
        cart = cart_for(g.user.id)
        cart_quantities = {item.product_id: item.quantity for item in cart.items} if cart else {}
        sort=request.args.get("sort","id")
        direction=request.args.get("direction","asc")
        return render_template("dashboard.html", title="Dashboard", name=g.user.name,
            result=catalog(q,category,page,deals=deals,sort=sort,direction=direction),
            categories=find("categories",sort=("name",ASCENDING)),q=q,category=category,deals=deals,
            cart_quantities=cart_quantities,sort=sort,direction=direction)

    @app.post("/cart/<action>/<int:product_id>")
    @login_required
    def cart_action(action, product_id):
        if action not in ("add","decrease","remove"):
            raise DomainError("Invalid cart action.")
        change_cart(g.user.id,product_id,action)
        source = request.form.get("source")
        if source == "cart":
            return redirect(url_for("view_cart"))
        if source == "dashboard":
            if action == "add":
                flash("Product added to cart.")
            page = max(request.form.get("page", 1, type=int), 1)
            category = request.form.get("category", type=int)
            q = request.form.get("q", "")[:100]
            deals = request.form.get("deals") == "1"
            return redirect(url_for("dashboard", page=page, category=category, q=q,
                                    deals=1 if deals else None))
        if action!="add":
            return redirect(url_for("view_cart"))
        flash("Product added to cart.")
        return redirect(url_for("dashboard"))

    @app.get("/cart")
    @login_required
    def view_cart():
        return render_template("cart.html",title="Shopping Cart",checkout_key=uuid4().hex,
                               **cart_summary(cart_for(g.user.id)))

    @app.post("/checkout")
    @login_required
    def checkout():
        order = place_order(g.user.id,request.form.get("coupon",""),request.form.get("payment","success"),
                            request.form.get("idempotency_key"))
        return render_template("checkout.html",title="Order Confirmation",total=order.total,order=order)

    @app.get("/orders")
    @login_required
    def orders():
        filters = {} if g.user.role == "admin" else {"user_id": g.user.id}
        result = paginate("orders",filters,max(request.args.get("page",1,type=int),1),20,("_id",DESCENDING))
        return render_template("orders.html",title="Order History",result=result)

    @app.get("/orders/<int:order_id>")
    @login_required
    def order_detail(order_id):
        order = get("orders",order_id)
        if not order or (order.user_id!=g.user.id and g.user.role!="admin"):
            raise DomainError("Order not found.",404)
        return render_template("order_detail.html",title="Order",order=order)

    @app.get("/admin")
    @admin_required
    def admin():
        count,total = revenue()
        products = paginate("products",{},max(request.args.get("page",1,type=int),1),20,("_id",DESCENDING))
        return render_template("admin.html",title="Administration",count=count,total=total,daily=revenue_by_day(),
            products=products,categories=find("categories",sort=("name",ASCENDING)),coupons=find("coupons",sort=("code",ASCENDING)))

    @app.post("/admin/products")
    @admin_required
    def admin_product():
        save_product(request.form)
        return redirect(url_for("admin"))

    @app.route("/admin/products/<int:product_id>",methods=["GET","POST"])
    @admin_required
    def edit_product(product_id):
        product = get("products",product_id)
        if not product:
            raise DomainError("Product not found.",404)
        if request.method=="POST":
            save_product(request.form,product)
            return redirect(url_for("admin"))
        return render_template("product_form.html",title="Edit Product",product=product,categories=find("categories",sort=("name",ASCENDING)))

    @app.post("/admin/categories")
    @admin_required
    def admin_category():
        save_category(request.form)
        return redirect(url_for("admin"))

    @app.post("/admin/coupons")
    @admin_required
    def admin_coupon():
        save_coupon(request.form)
        return redirect(url_for("admin"))


api = Blueprint("api",__name__)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data,dict):
        raise DomainError("Expected a JSON object.")
    return data


def product_json(p):
    return dict(id=p.id,sku=p.sku,name=p.name,description=p.description,category_id=p.category_id,
        price=str(p.price),old_price=str(p.old_price) if p.old_price is not None else None,
        stock=p.stock,icon=p.icon,highlight=p.highlight,active=p.active,image_url=getattr(p,"image_url","") or "")


def order_json(o):
    return dict(id=o.id,created_at=o.created_at.isoformat(),status=o.status,subtotal=str(o.subtotal),
        discount=str(o.discount),total=str(o.total),coupon=o.coupon_code,payment=o.payment.status,
        refunded_total=str(getattr(o,"refunded_total",Decimal("0.00"))),
        items=[dict(product_id=i.product_id,name=i.name,price=str(i.price),quantity=i.quantity) for i in o.items])


@api.get("/csrf")
def csrf_token():
    return jsonify(csrf_token=generate_csrf())


@api.post("/auth/register")
def register_api():
    d=body()
    user=register(str(d.get("name","")),str(d.get("email","")),str(d.get("password","")))
    return jsonify(id=user.id,email=user.email,role=user.role),201


@api.post("/auth/login")
def login_api():
    d=body()
    user=authenticate(str(d.get("email","")),str(d.get("password","")))
    return jsonify(id=user.id,email=user.email,role=user.role)


@api.post("/auth/logout")
@login_required
def logout_api():
    session.clear()
    return jsonify(ok=True)


@api.get("/categories")
@login_required
def categories():
    return jsonify(items=[dict(id=c.id,name=c.name) for c in find("categories",sort=("name",ASCENDING))])


@api.get("/products")
@login_required
def products():
    page=max(request.args.get("page",1,type=int),1)
    size=min(max(request.args.get("per_page",12,type=int),1),100)
    result=catalog(request.args.get("q","")[:100],request.args.get("category",type=int),page,size,
                   request.args.get("deals")=="1",request.args.get("sort","id"),request.args.get("direction","asc"))
    return jsonify(items=[product_json(p) for p in result.items],page=page,pages=result.pages,total=result.total)


@api.get("/products/<int:product_id>")
@login_required
def product_detail(product_id):
    p=get("products",product_id)
    if not p or not p.active:
        raise DomainError("Product not found.",404)
    return jsonify(product_json(p))


@api.get("/cart")
@login_required
def cart():
    s=cart_summary(cart_for(g.user.id),request.args.get("coupon",""))
    s.pop("coupon")
    return jsonify(s)


@api.post("/cart/<int:product_id>/<action>")
@login_required
def cart_change(product_id,action):
    if action not in ("add","decrease","remove"):
        raise DomainError("Invalid cart action.")
    change_cart(g.user.id,product_id,action)
    return jsonify(ok=True)


@api.post("/checkout")
@login_required
def checkout():
    d=body()
    key=d.get("idempotency_key")
    return jsonify(order_json(place_order(g.user.id,str(d.get("coupon","")),
        str(d.get("payment","success")),key))),201


@api.get("/orders")
@login_required
def orders():
    filters={} if g.user.role=="admin" else {"user_id":g.user.id}
    result=paginate("orders",filters,max(request.args.get("page",1,type=int),1),20,("_id",DESCENDING))
    return jsonify(items=[order_json(o) for o in result.items],pages=result.pages,total=result.total)


@api.get("/orders/<int:order_id>")
@login_required
def order_detail(order_id):
    o=get("orders",order_id)
    if not o or (o.user_id!=g.user.id and g.user.role!="admin"):
        raise DomainError("Order not found.",404)
    return jsonify(order_json(o))


@api.post("/payments/webhook")
def payment_webhook():
    initialize_indexes()
    import hashlib
    import hmac
    secret=os.environ.get("PAYMENT_WEBHOOK_SECRET","local-mock-payment-secret").encode()
    signature=request.headers.get("X-Mock-Signature","")
    expected=hmac.new(secret,request.get_data(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature,expected):
        raise DomainError("Invalid payment signature.",401)
    event=body()
    event_id=str(event.get("event_id","")).strip()
    transaction_id=str(event.get("transaction_id","")).strip()
    status=str(event.get("status","")).lower()
    if not event_id or len(event_id)>128 or not transaction_id or len(transaction_id)>128 or status not in ("succeeded","failed"):
        raise DomainError("Invalid payment event.")
    db=database()
    order=get("orders",event.get("order_id"))
    if not order:
        raise DomainError("Order not found.",404)
    try:
        db.webhook_events.insert_one({"event_id":event_id,"order_id":order.id,
            "transaction_id":transaction_id,"status":status,"received_at":now()})
    except DuplicateKeyError:
        return jsonify(ok=True,duplicate=True)
    if status=="succeeded":
        result=db.orders.update_one({"_id":order.id},
            {"$push":{"payment.transactions":{"id":transaction_id,"event_id":event_id,"status":status,"received_at":now()}}})
        db.orders.update_one({"_id":order.id},{"$set":{"payment.status":"succeeded"}})
    else:
        result=db.orders.update_one({"_id":order.id,"status":"paid"},
            {"$set":{"status":"payment_failed","payment.status":"failed"},
             "$push":{"payment.transactions":{"id":transaction_id,"event_id":event_id,"status":status,"received_at":now()}}})
        if result.modified_count:
            for item in order.items:
                db.products.update_one({"_id":item.product_id},{"$inc":{"stock":item.quantity}})
    return jsonify(ok=True,duplicate=False)


@api.post("/orders/<int:order_id>/refunds")
@admin_required
def refund_order(order_id):
    initialize_indexes()
    order=get("orders",order_id)
    if not order:
        raise DomainError("Order not found.",404)
    payload=body()
    try:
        amount=order.total-getattr(order,"refunded_total",Decimal("0.00"))
    except Exception:
        raise DomainError("Invalid refund amount.")
    refunded=getattr(order,"refunded_total",Decimal("0.00"))
    if not amount.is_finite() or amount<=0 or amount>order.total-refunded:
        raise DomainError("Refund amount exceeds the remaining order balance.")
    version=getattr(order,"refund_version",0)
    version_filter={"refund_version":version} if version else {
        "$or":[{"refund_version":0},{"refund_version":{"$exists":False}}]}
    result=database().orders.update_one({"_id":order_id,**version_filter},
        {"$inc":{"refund_version":1},"$set":{"refunded_total":encode(refunded+amount),
        "status":"refunded" if refunded+amount==order.total else "partially_refunded"},
        "$push":{"refunds":{"id":uuid4().hex,"amount":encode(amount),"created_at":now()}}})
    if not result.modified_count:
        raise DomainError("Order changed during refund. Reload and retry.",409)
    updated=get("orders",order_id)
    return jsonify(id=order_id,refunded_total=str(updated.refunded_total),remaining=str(order.total-updated.refunded_total)),201


@api.post("/admin/products")
@admin_required
def create_product():
    return jsonify(product_json(save_product(body()))),201


@api.put("/admin/products/<int:product_id>")
@admin_required
def update_product(product_id):
    p=get("products",product_id)
    if not p:
        raise DomainError("Product not found.",404)
    return jsonify(product_json(save_product(body(),p)))


@api.post("/admin/categories")
@admin_required
def create_category():
    c=save_category(body())
    return jsonify(id=c.id,name=c.name),201


@api.put("/admin/categories/<int:category_id>")
@admin_required
def update_category(category_id):
    c=get("categories",category_id)
    if not c:
        raise DomainError("Category not found.",404)
    c=save_category(body(),c)
    return jsonify(id=c.id,name=c.name)


@api.post("/admin/coupons")
@admin_required
def create_coupon():
    c=save_coupon(body())
    return jsonify(id=c.id,code=c.code,percent=c.percent,active=c.active),201


@api.put("/admin/coupons/<int:coupon_id>")
@admin_required
def update_coupon(coupon_id):
    c=get("coupons",coupon_id)
    if not c:
        raise DomainError("Coupon not found.",404)
    c=save_coupon(body(),c)
    return jsonify(id=c.id,code=c.code,percent=c.percent,active=c.active)


@api.get("/admin/revenue")
@admin_required
def analytics():
    count,total=revenue()
    return jsonify(paid_orders=count,revenue=str(total),daily=[dict(day=str(d),orders=n,revenue=str(v)) for d,n,v in revenue_by_day()])

EXTRA_TEMPLATES = {'admin.html': '{% extends "base.html" %}{% block content %}<h1>Store Administration</h1>\n<div class="summary"><h2>Revenue analytics</h2><p>Paid orders: <strong>{{ count }}</strong></p><p>Revenue: <strong>₹{{ "{:,.2f}".format(total) }}</strong></p><details><summary>Last 30 days</summary>{% for day, n, amount in daily %}<p>{{ day }} · {{ n }} orders · ₹{{ amount }}</p>{% else %}<p>No recent orders.</p>{% endfor %}</details></div>\n<div class="summary"><h2>Products</h2><details><summary>Add product</summary>\n<form method="post" action="{{ url_for(\'admin_product\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}">\n{% for field in [\'name\',\'sku\',\'price\',\'old_price\',\'stock\',\'description\',\'icon\',\'highlight\',\'image_url\'] %}<label>{{ field|replace(\'_\',\' \')|title }}<input name="{{ field }}" {% if field in [\'name\',\'sku\',\'price\',\'stock\'] %}required{% endif %}></label>{% endfor %}\n<label>Category<select name="category_id">{% for c in categories %}<option value="{{ c.id }}">{{ c.name }}</option>{% endfor %}</select></label><button>Create Product</button></form></details>\n{% for p in products.items %}<p><a href="{{ url_for(\'edit_product\', product_id=p.id) }}">{{ p.name }}</a> · {{ p.sku }} · Stock {{ p.stock }} · {{ \'Active\' if p.active else \'Inactive\' }}</p>{% endfor %}\n<div class="pagination">{% if products.has_prev %}<a href="?page={{ products.prev_num }}">Previous</a>{% endif %} Page {{ products.page }} {% if products.has_next %}<a href="?page={{ products.next_num }}">Next</a>{% endif %}</div></div>\n<div class="summary"><h2>Categories</h2>{% for c in categories %}<span>{{ c.name }} · </span>{% endfor %}\n<form method="post" action="{{ url_for(\'admin_category\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><label>Name<input name="name" required></label><button>Add Category</button></form></div>\n<div class="summary"><h2>Coupons</h2>{% for c in coupons %}<p>{{ c.code }} · {{ c.percent }}% · {{ \'Active\' if c.active else \'Inactive\' }}</p>{% endfor %}\n<form method="post" action="{{ url_for(\'admin_coupon\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><label>Code<input name="code" required></label><label>Percent<input name="percent" type="number" min="1" max="100" required></label><label>Expires at (optional)<input name="expires_at" type="datetime-local"></label><button>Add Coupon</button></form></div>\n{% endblock %}', 'orders.html': '{% extends "base.html" %}{% block content %}<h1>Order History</h1><div class="summary order-history"><div class="order-history-table-wrap"><table class="order-history-table"><thead><tr><th scope="col">Order ID</th><th scope="col">Date</th><th scope="col">Amount</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead><tbody>\n{% for o in result.items %}<tr><td><a href="{{ url_for(\'order_detail\', order_id=o.id) }}">#{{ o.id }}</a></td><td>{{ o.created_at.date() }}</td><td>₹{{ "{:,.2f}".format(o.total) }}</td><td>{{ o.status }}</td><td><a class="order-view" href="{{ url_for(\'order_detail\', order_id=o.id) }}">View</a></td></tr>\n{% else %}<tr><td class="order-history-empty" colspan="5">No orders yet.</td></tr>{% endfor %}</tbody></table></div></div>\n<div class="pagination">{% if result.has_prev %}<a href="?page={{ result.prev_num }}">← Previous</a>{% endif %} Page {{ result.page }} {% if result.has_next %}<a href="?page={{ result.next_num }}">Next →</a>{% endif %}</div>{% endblock %}', 'product_form.html': '{% extends "base.html" %}{% block content %}<h1>{{ \'Edit Product\' if product else \'New Product\' }}</h1>\n<div class="summary"><form method="post" action="{{ url_for(\'edit_product\', product_id=product.id) if product else url_for(\'admin_product\') }}">\n<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">\n{% for field in [\'name\',\'sku\',\'price\',\'old_price\',\'stock\',\'description\',\'icon\',\'highlight\',\'image_url\'] %}\n<label>{{ field|replace(\'_\',\' \')|title }}<input name="{{ field }}" value="{{ (product|attr(field)) if product and (product|attr(field)) is not none else \'\' }}" {% if field in [\'name\',\'sku\',\'price\',\'stock\'] %}required{% endif %}></label>\n{% endfor %}\n<label>Category<select name="category_id">{% for c in categories %}<option value="{{ c.id }}" {% if product and product.category_id == c.id %}selected{% endif %}>{{ c.name }}</option>{% endfor %}</select></label>\n<label>Active<select name="active"><option value="true">Yes</option><option value="false" {% if product and not product.active %}selected{% endif %}>No</option></select></label>\n<button>Save Product</button></form></div>{% endblock %}', 'order_detail.html': '{% extends "base.html" %}{% block content %}<h1>Order #{{ order.id }}</h1><div class="summary">\n<p>{{ order.created_at }} · {{ order.status }}</p>{% for i in order.items %}<p>{{ i.name }} × {{ i.quantity }} · ₹{{ "{:,.2f}".format(i.price * i.quantity) }}</p>{% endfor %}\n<p>Subtotal ₹{{ order.subtotal }} · Discount ₹{{ order.discount }}</p><h2>Total ₹{{ order.total }}</h2>\n<p>Payment: {{ order.payment.status if order.payment else \'none\' }}</p></div><a href="{{ url_for(\'orders\') }}">Order history</a>{% endblock %}', 'error.html': '{% extends "base.html" %}{% block content %}<div class="empty-cart"><h1>Request error</h1><p>{{ message }}</p><a href="{{ url_for(\'dashboard\') if current_user else url_for(\'login\') }}">Return to store</a></div>{% endblock %}'}
COMPOSE_CONFIG = 'services:\n  db:\n    image: mongo:7\n    volumes:\n      - mongo_data:/data/db\n    healthcheck:\n      test: ["CMD", "mongosh", "--quiet", "--eval", "db.adminCommand({ping:1})"]\n      interval: 3s\n      timeout: 3s\n      retries: 20\n  web:\n    image: python:3.12-slim\n    working_dir: /app\n    volumes:\n      - .:/app\n    ports:\n      - "5010:5010"\n    environment:\n      MONGO_URI: mongodb://db:27017/techstore\n      SECRET_KEY: ${SECRET_KEY:-local-compose-demo-change-me}\n    depends_on:\n      db:\n        condition: service_healthy\n    command: sh -c "pip install -r requirements.txt && flask --app app db-upgrade && exec gunicorn --bind 0.0.0.0:5010 --workers 2 --access-logfile - app:app"\nvolumes:\n  mongo_data:\n'

def reserve_ids(collection, count):
    doc=database().counters.find_one_and_update({"_id":collection},{"$inc":{"value":count}},
        upsert=True,return_document=ReturnDocument.AFTER)
    return range(doc["value"]-count+1,doc["value"]+1)


def seed(product_count, order_count):
    initialize_indexes()
    db=database()
    if user_by_email("test@demo.com"):
        raise click.ClickException("Seed data already exists. Use a fresh database.")
    rng=Random(42)
    cats=[save_category({"name":n}) for n in ("Audio","Accessories","Wearables","Computing","Power")]
    password=generate_password_hash("Test@12345")
    users=[]
    for email,name,role in [("test@demo.com","Test User","customer"),("admin@demo.com","Store Admin","admin")]+[
        (f"customer{i}@example.test",f"Customer {i}","customer") for i in range(1,26)]:
        users.append(insert("users",dict(email=email,name=name,role=role,password_hash=password,created_at=now())))
        insert("carts",dict(user_id=users[-1].id,items=[],version=0))
    save_coupon(dict(code="WELCOME10",percent=10))
    save_coupon(dict(code="SAVE20",percent=20))
    base=[("Wireless Headphones","🎧",1499,1999,"Bestseller"),("Mechanical Keyboard","⌨️",999,1299,"Popular"),
          ("Wireless Mouse","🖱️",599,799,"New"),("Smart Watch","⌚",2499,2999,"Trending"),
          ("Bluetooth Speaker","🔊",1299,None,None),("USB-C Charger","🔌",799,None,None)]
    products=[]
    for i,ident in enumerate(reserve_ids("products",product_count)):
        if i<len(base):
            name,icon,price,old,highlight=base[i]
        else:
            stem,icon,_,_,_=base[i%len(base)]
            name,price,old,highlight=f"{stem} Series {i//len(base)+1}",rng.randrange(299,9999),None,None
        products.append(dict(_id=ident,sku=f"TECH-{i+1:06d}",name=name,icon=icon,price=Decimal(price),
            old_price=Decimal(old) if old else None,highlight=highlight,stock=rng.randint(20,250),
            category_id=cats[[0,3,1,2,0,4][i%6]].id,description=f"{name} for everyday use.",active=True))
    db.products.insert_many(encode(products))
    for start in range(0,order_count,500):
        batch=[]
        for ident in reserve_ids("orders",min(500,order_count-start)):
            p=rng.choice(products)
            qty=rng.randint(1,3)
            total=p["price"]*qty
            batch.append(dict(_id=ident,user_id=rng.choice(users).id,created_at=now()-timedelta(days=rng.randrange(180),minutes=rng.randrange(1440)),
                subtotal=total,discount=Decimal("0"),total=total,coupon_code=None,status="paid",
                items=[dict(product_id=p["_id"],name=p["name"],price=p["price"],quantity=qty)],
                payment=dict(reference=uuid4().hex,amount=total,status="succeeded"),checkout_token=uuid4().hex))
        db.orders.insert_many(encode(batch))


def create_app(config=None):
    app=Flask(__name__,template_folder="templates",static_folder="static")
    app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        MONGO_URI=os.environ.get("MONGO_URI","mongodb://localhost:27017/techstore"),
        SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SECURE_COOKIES")=="1",MAX_CONTENT_LENGTH=1024*1024)
    if config:
        app.config.update(config)
    uri=app.config["MONGO_URI"]
    client=MongoClient(uri,serverSelectionTimeoutMS=3000,tz_aware=True,
                       event_listeners=app.config.get("MONGO_EVENT_LISTENERS",[]))
    if app.config.get("MONGO_EVENT_LISTENERS"):
        app.extensions["mongo_query_listener"]=app.config["MONGO_EVENT_LISTENERS"][0]
    from pymongo.uri_parser import parse_uri
    dbname=app.config.get("MONGO_DB") or parse_uri(uri).get("database") or "techstore"
    app.extensions["techstore_mongo"]=client[dbname]
    app.jinja_loader=ChoiceLoader([app.jinja_loader,DictLoader(EXTRA_TEMPLATES)])
    handler=logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(message)s'))
    app.logger.handlers=[handler]
    app.logger.setLevel(logging.INFO)

    @app.before_request
    def identify():
        g.request_id=uuid4().hex
        g.started=time.monotonic()
        g.user=None
        if session.get("mongo_user_id"):
            g.user=get("users",session["mongo_user_id"])

    csrf.init_app(app)

    @app.after_request
    def log_request(response):
        response.headers["X-Request-ID"]=g.request_id
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        if not request.path.startswith("/static/"):
            app.logger.info(json.dumps(dict(event="http_request",request_id=g.request_id,method=request.method,
                path=request.path,status=response.status_code,duration_ms=round((time.monotonic()-g.started)*1000,2))))
        return response

    def error_response(message,status):
        if request.path.startswith("/api/"):
            return jsonify(error=message),status
        if request.endpoint=="signup":
            return render_template("signup.html",title="Sign up",msg=message),status
        return render_template("error.html",title="Request error",message=message),status

    @app.errorhandler(DomainError)
    def domain_error(error):
        return error_response(str(error),error.status)

    @app.errorhandler(PyMongoError)
    def mongo_error(error):
        app.logger.error(json.dumps(dict(event="mongodb_error",error_type=type(error).__name__)))
        return error_response("MongoDB is unavailable. Check that the local MongoDB server is running.",503)

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        return error_response("Invalid or expired form token. Refresh and try again.",400)

    @app.errorhandler(404)
    def missing(error):
        return error_response("Page not found.",404)

    register_routes(app)
    app.register_blueprint(api,url_prefix="/api")

    @app.cli.command("db-upgrade")
    def db_upgrade():
        initialize_indexes()
        recover_stale_checkouts()
        click.echo("MongoDB indexes are ready.")

    @app.cli.command("seed")
    @click.option("--products",type=click.IntRange(1,10000),default=60)
    @click.option("--orders",type=click.IntRange(0,10000),default=100)
    def seed_command(products,orders):
        seed(products,orders)
        click.echo(f"Seeded {products} products and {orders} orders.")

    @app.cli.command("compose-config")
    def compose_command():
        click.echo(COMPOSE_CONFIG)
    return app




app=create_app()

import pytest


class QueryCounter(monitoring.CommandListener):
    def __init__(self):
        self.commands=[]

    def started(self,event):
        self.commands.append((event.command_name,event.command))

    def succeeded(self,event):
        pass

    def failed(self,event):
        pass


@pytest.fixture
def store_app():
    uri=os.environ.get("MONGO_TEST_URI","mongodb://localhost:27017")
    probe=MongoClient(uri,serverSelectionTimeoutMS=1000)
    try:
        probe.admin.command("ping")
    except PyMongoError:
        probe.close()
        pytest.skip("Local MongoDB is unavailable")
    name="techstore_test_"+uuid4().hex
    counter=QueryCounter()
    application=create_app({"TESTING":True,"SECRET_KEY":"test-secret","MONGO_URI":uri,"MONGO_DB":name,
                            "WTF_CSRF_ENABLED":False,"MONGO_EVENT_LISTENERS":[counter]})
    application.extensions["query_counter"]=counter
    with application.app_context():
        initialize_indexes()
        register("Test User","customer@example.test","password123")
        admin=register("Admin","admin@example.test","password123")
        database().users.update_one({"_id":admin.id},{"$set":{"role":"admin"}})
        c=save_category({"name":"Audio"})
        save_product(dict(name="Headphones",sku="A1",price="100",stock=3,category_id=c.id))
        save_coupon(dict(code="SAVE10",percent=10))
    yield application
    probe.drop_database(name)
    application.extensions["techstore_mongo"].client.close()
    probe.close()


@pytest.fixture
def client(store_app):
    return store_app.test_client()


def test_signup_and_login(client):
    r=client.post("/signup",data=dict(name="New",email="new@example.test",password="password123",confirm="password123"),follow_redirects=True)
    assert r.status_code==200 and b"Account created" in r.data
    assert client.post("/",data=dict(email="new@example.test",password="password123")).status_code==302
    assert client.get("/dashboard").status_code==200


def test_cart_count_after_decreasing_quantity(client):
    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    assert client.post("/api/cart/1/add").status_code==200
    assert client.post("/api/cart/1/add").status_code==200
    assert client.post("/api/cart/1/decrease").status_code==200

    response=client.get("/cart")
    assert response.status_code==200
    assert b'class="cart-badge">1</span>' in response.data
    assert b"1 item(s) in your cart" in response.data


def test_decreasing_single_quantity_preserves_other_cart_items(client,store_app):
    with store_app.app_context():
        first_product_id=find("products",sort=("_id",ASCENDING))[0].id
        category=find("categories",sort=("_id",ASCENDING))[0]
        other_product=save_product(dict(name="Speaker",sku="A2",price="80",stock=3,category_id=category.id))

    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    assert client.post(f"/api/cart/{first_product_id}/add").status_code==200
    assert client.post(f"/api/cart/{other_product.id}/add").status_code==200
    assert client.post(f"/api/cart/{other_product.id}/decrease").status_code==200

    cart=client.get("/api/cart").json
    assert [(item["id"],item["quantity"]) for item in cart["items"]]==[(first_product_id,1)]


def test_checkout_and_roles(store_app,client):
    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    assert client.post("/api/admin/categories",json=dict(name="No")).status_code==403
    assert client.post("/api/cart/1/add").status_code==200
    assert client.post("/api/cart/1/add").status_code==200
    assert client.post("/api/checkout",json=dict(payment="decline")).status_code==402
    assert client.get("/api/orders").json["total"]==0
    with store_app.app_context():
        assert get("products",1).stock==3
    r=client.post("/api/checkout",json=dict(coupon="SAVE10"))
    assert r.status_code==201 and r.json["total"]=="180.00"
    assert client.get("/api/orders").json["total"]==1
    with store_app.app_context():
        assert get("products",1).stock==1


def test_order_history_is_scoped_to_each_customer(store_app,client):
    with store_app.app_context():
        register("Second Customer","second-customer@example.test","password123")

    first_client=client
    second_client=store_app.test_client()
    first_client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    second_client.post("/api/auth/login",json=dict(email="second-customer@example.test",password="password123"))

    assert first_client.post("/api/cart/1/add").status_code==200
    first_order=first_client.post("/api/checkout").json["id"]
    assert second_client.post("/api/cart/1/add").status_code==200
    second_order=second_client.post("/api/checkout").json["id"]

    first_api=first_client.get("/api/orders").json
    second_api=second_client.get("/api/orders").json
    assert first_api["total"]==1 and [o["id"] for o in first_api["items"]]==[first_order]
    assert second_api["total"]==1 and [o["id"] for o in second_api["items"]]==[second_order]

    first_html=first_client.get("/orders").data.decode()
    second_html=second_client.get("/orders").data.decode()
    for header in ("Order ID", "Date", "Amount", "Status", "Action"):
        assert f"<th scope=\"col\">{header}</th>" in first_html
    assert f"#{first_order}" in first_html and f"#{second_order}" not in first_html
    assert f'href="/orders/{first_order}"' in first_html and "View" in first_html
    assert f"#{second_order}" in second_html and f"#{first_order}" not in second_html
    assert f'href="/orders/{second_order}"' in second_html and "View" in second_html

    admin_client=store_app.test_client()
    admin_client.post("/api/auth/login",json=dict(email="admin@example.test",password="password123"))
    assert admin_client.get("/api/orders").json["total"]==2
    admin_html=admin_client.get("/orders").data.decode()
    assert f"#{first_order}" in admin_html and f"#{second_order}" in admin_html
    assert f'href="/orders/{first_order}"' in admin_html and f'href="/orders/{second_order}"' in admin_html


def test_catalog_and_admin(client,store_app):
    with store_app.app_context():
        category=find("categories",sort=("_id",ASCENDING))[0]
        save_product(dict(name="Speaker",sku="A2",price="80",stock=3,category_id=category.id))
    client.post("/api/auth/login",json=dict(email="admin@example.test",password="password123"))
    empty_query_dashboard=client.get("/dashboard?q=").data.decode()
    assert "Headphones" in empty_query_dashboard and "Speaker" in empty_query_dashboard
    assert client.get("/api/products?q=head&per_page=1").json["total"]==1
    lowercase_search=client.get("/api/products?q=headphones").json
    assert lowercase_search["total"]==1 and lowercase_search["items"][0]["name"]=="Headphones"
    assert client.get("/admin").status_code==200
    assert client.post("/api/admin/categories",json=dict(name="Computing")).status_code==201


def test_numeric_sort_images_and_coupon_expiry(client,store_app):
    with store_app.app_context():
        category=find("categories",sort=("_id",ASCENDING))[0]
        save_product(dict(name="Keyboard",sku="K1",price="9",stock=2,category_id=category.id,
                          image_url="/static/keyboard.png"))
        save_product(dict(name="Monitor",sku="M1",price="1000",stock=2,category_id=category.id))
        save_coupon(dict(code="EXPIRED",percent=50,expires_at=(now()-timedelta(days=1)).isoformat()))
    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    result=client.get("/api/products?sort=price&direction=asc").json["items"]
    prices=[Decimal(p["price"]) for p in result]
    assert prices==sorted(prices)
    descending_result=client.get("/api/products?sort=price&direction=desc").json["items"]
    descending_prices=[Decimal(p["price"]) for p in descending_result]
    assert descending_prices==sorted(descending_prices,reverse=True)
    assert next(p for p in result if p["sku"]=="K1")["image_url"]=="/static/keyboard.png"
    assert client.post("/api/cart/1/add").status_code==200
    assert client.post("/api/checkout",json=dict(coupon="EXPIRED")).status_code==400
    with store_app.app_context():
        assert get("products",1).stock==3


def test_concurrent_checkout_submissions_reserve_inventory_once(store_app):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client = store_app.test_client()
    client.post("/api/auth/login", json=dict(email="customer@example.test", password="password123"))
    client.post("/api/cart/1/add")
    barrier = Barrier(2)

    def submit_checkout():
        with store_app.test_client() as concurrent_client:
            concurrent_client.post("/api/auth/login", json=dict(email="customer@example.test", password="password123"))
            barrier.wait()
            return concurrent_client.post("/api/checkout", json={})

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(lambda _: submit_checkout(), range(2)))

    assert sum(response.status_code == 201 for response in responses) == 1
    with store_app.app_context():
        customer = user_by_email("customer@example.test")
        assert database().orders.count_documents({"user_id": customer.id}) == 1
        assert get("products", 1).stock == 2


def test_checkout_idempotency_webhook_and_partial_refund(client,store_app):
    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    client.post("/api/cart/1/add")
    key="checkout-retry-1"
    first=client.post("/api/checkout",json=dict(coupon="SAVE10",idempotency_key=key))
    second=client.post("/api/checkout",json=dict(coupon="SAVE10",idempotency_key=key))
    assert first.status_code==second.status_code==201
    assert first.json["id"]==second.json["id"]
    payload=dict(event_id="event-1",transaction_id="txn-1",order_id=first.json["id"],status="succeeded")
    import hashlib,hmac
    raw=json.dumps(payload,separators=(",",":")).encode()
    signature=hmac.new(b"local-mock-payment-secret",raw,hashlib.sha256).hexdigest()
    headers={"X-Mock-Signature":signature}
    assert client.post("/api/payments/webhook",data=raw,headers={**headers,"Content-Type":"application/json"}).status_code==200
    duplicate=client.post("/api/payments/webhook",data=raw,headers={**headers,"Content-Type":"application/json"})
    assert duplicate.json["duplicate"] is True
    with store_app.app_context():
        assert len(get("orders",first.json["id"]).payment.transactions)==1
    client.post("/api/auth/logout")
    client.post("/api/auth/login",json=dict(email="admin@example.test",password="password123"))
    first_refund=client.post(f"/api/orders/{first.json['id']}/refunds",json=dict(amount="25.00"))
    second_refund=client.post(f"/api/orders/{first.json['id']}/refunds",json=dict(amount="25.00"))
    assert first_refund.status_code==201, first_refund.get_json()
    assert second_refund.status_code==201, second_refund.get_json()
    assert second_refund.json["refunded_total"]=="50.00"
    assert client.post(f"/api/orders/{first.json['id']}/refunds",json=dict(amount="999")).status_code==400


def test_checkout_uses_one_product_read_for_many_items(client,store_app):
    with store_app.app_context():
        category=find("categories",sort=("_id",ASCENDING))[0]
        for index in range(2,7):
            save_product(dict(name=f"Product {index}",sku=f"P{index}",price="10",stock=5,category_id=category.id))
    client.post("/api/auth/login",json=dict(email="customer@example.test",password="password123"))
    for product_id in range(1,7):
        assert client.post(f"/api/cart/{product_id}/add").status_code==200
    counter=store_app.extensions["query_counter"]
    counter.commands.clear()
    assert client.post("/api/checkout",json={}).status_code==201
    product_reads=sum(1 for name,command in counter.commands if name=="find" and command.get("find")=="products")
    assert product_reads==2

if __name__ == '__main__':
    app.run(host='0.0.0.0',port=5010,debug=False)
