"""TechStore application.

Run locally with python app.py after setting DATABASE_URL and SECRET_KEY.
Initialize with flask --app app db-upgrade and flask --app app seed.
Run tests with pytest app.py.
For Compose, use flask --app app compose-config | docker compose -f - up -d.
Demo accounts are test@demo.com and admin@demo.com, password Test@12345.
"""

from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
csrf = CSRFProtect()


from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash



def now():
    return datetime.now(timezone.utc)


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(254), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="customer")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    __table_args__ = (db.CheckConstraint("role IN ('customer', 'admin')", name="ck_user_role"),)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Category(db.Model):
    __tablename__ = "categories"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)


class Product(db.Model):
    __tablename__ = "products"
    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False, default="")
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False, index=True)
    price = db.Column(db.Numeric(12, 2), nullable=False)
    old_price = db.Column(db.Numeric(12, 2))
    stock = db.Column(db.Integer, nullable=False, default=0)
    icon = db.Column(db.String(24), nullable=False, default="📦")
    highlight = db.Column(db.String(30))
    active = db.Column(db.Boolean, nullable=False, default=True)
    category = db.relationship("Category")
    __table_args__ = (db.CheckConstraint("price >= 0 AND stock >= 0", name="ck_product_values"),)


class Cart(db.Model):
    __tablename__ = "carts"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    items = db.relationship("CartItem", cascade="all, delete-orphan")


class CartItem(db.Model):
    __tablename__ = "cart_items"
    id = db.Column(db.Integer, primary_key=True)
    cart_id = db.Column(db.Integer, db.ForeignKey("carts.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    product = db.relationship("Product")
    __table_args__ = (db.UniqueConstraint("cart_id", "product_id"), db.CheckConstraint("quantity > 0", name="ck_cart_quantity"))


class Coupon(db.Model):
    __tablename__ = "coupons"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(40), nullable=False, unique=True)
    percent = db.Column(db.Integer, nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    __table_args__ = (db.CheckConstraint("percent > 0 AND percent <= 100", name="ck_coupon_percent"),)


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now, index=True)
    subtotal = db.Column(db.Numeric(14, 2), nullable=False)
    discount = db.Column(db.Numeric(14, 2), nullable=False)
    total = db.Column(db.Numeric(14, 2), nullable=False)
    coupon_code = db.Column(db.String(40))
    status = db.Column(db.String(20), nullable=False, default="paid")
    items = db.relationship("OrderItem", cascade="all, delete-orphan")
    payment = db.relationship("Payment", uselist=False, cascade="all, delete-orphan")


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    name = db.Column(db.String(160), nullable=False)
    price = db.Column(db.Numeric(12, 2), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)


class Payment(db.Model):
    __tablename__ = "payments"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), unique=True, nullable=False)
    reference = db.Column(db.String(64), unique=True, nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False)


from sqlalchemy import select




def user_by_email(email):
    return db.session.scalar(select(User).where(User.email == email))


def cart_for(user_id, lock=False):
    stmt = select(Cart).where(Cart.user_id == user_id)
    return db.session.scalar(stmt.with_for_update() if lock else stmt)


def catalog(query="", category=None, page=1, per_page=12, deals=False):
    stmt = select(Product).where(Product.active.is_(True))
    if query:
        stmt = stmt.where(Product.name.icontains(query, autoescape=True) | Product.sku.icontains(query, autoescape=True))
    if category:
        stmt = stmt.where(Product.category_id == category)
    if deals:
        stmt = stmt.where(Product.old_price > Product.price)
    return db.paginate(stmt.order_by(Product.id), page=page, per_page=per_page, error_out=False)


def orders_for(user_id, page):
    return db.paginate(select(Order).where(Order.user_id == user_id).order_by(Order.id.desc()), page=page, per_page=20, error_out=False)


def coupon_by_code(code):
    return db.session.scalar(select(Coupon).where(Coupon.code == code, Coupon.active.is_(True)))


from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4
from sqlalchemy import select, func





class DomainError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def register(name, email, password):
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > 120 or "@" not in email or len(email) > 254 or not 8 <= len(password) <= 128:
        raise DomainError("Enter a valid name, email and password (8–128 characters).")
    if user_by_email(email):
        raise DomainError("Email already registered.", 409)
    user = User(name=name, email=email, role="customer")
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    db.session.add(Cart(user_id=user.id))
    db.session.commit()
    return user


def change_cart(user_id, product_id, action):
    cart = cart_for(user_id, lock=True)
    if not cart:
        raise DomainError("Cart not found.", 404)
    product = db.session.get(Product, product_id)
    if not product:
        raise DomainError("Product not found.", 404)
    item = next((i for i in cart.items if i.product_id == product_id), None)
    if action == "add":
        quantity = (item.quantity if item else 0) + 1
        if not product.active or quantity > product.stock:
            raise DomainError("Insufficient stock.", 409)
        if item:
            item.quantity = quantity
        else:
            cart.items.append(CartItem(product_id=product_id, quantity=1))
    elif item and action == "decrease" and item.quantity > 1:
        item.quantity -= 1
    elif item:
        cart.items.remove(item)
    db.session.commit()


def cart_summary(cart, code=""):
    items = []
    for item in cart.items:
        p = item.product
        items.append(dict(id=p.id, name=p.name, icon=p.icon, price=p.price,
                          quantity=item.quantity, subtotal=p.price * item.quantity))
    subtotal = sum((i["subtotal"] for i in items), Decimal("0.00"))
    coupon = coupon_by_code(code.strip().upper()) if code else None
    if code and not coupon:
        raise DomainError("Invalid or inactive coupon.")
    discount = (subtotal * Decimal(coupon.percent) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) if coupon else Decimal("0.00")
    return dict(items=items, subtotal=subtotal, discount=discount, total=subtotal-discount,
                count=sum(i["quantity"] for i in items), coupon=coupon)


def place_order(user_id, code="", payment_method="success"):
    cart = cart_for(user_id, lock=True)
    if not cart or not cart.items:
        raise DomainError("Cart is empty.")
    ids = sorted(i.product_id for i in cart.items)
    products = {p.id: p for p in db.session.scalars(
        select(Product).where(Product.id.in_(ids)).order_by(Product.id).with_for_update())}
    for item in cart.items:
        p = products.get(item.product_id)
        if not p or not p.active or p.stock < item.quantity:
            raise DomainError("A product is unavailable or has insufficient stock.", 409)
    summary = cart_summary(cart, code)
    if payment_method != "success":
        raise DomainError("Simulated payment declined.", 402)
    order = Order(user_id=user_id, subtotal=summary["subtotal"], discount=summary["discount"],
                  total=summary["total"], coupon_code=summary["coupon"].code if summary["coupon"] else None, status="paid")
    for item in cart.items:
        p = products[item.product_id]
        p.stock -= item.quantity
        order.items.append(OrderItem(product_id=p.id, name=p.name, price=p.price, quantity=item.quantity))
    order.payment = Payment(reference=uuid4().hex, amount=order.total, status="succeeded")
    cart.items.clear()
    db.session.add(order)
    db.session.commit()
    return order


def revenue():
    return db.session.execute(select(func.count(Order.id), func.coalesce(func.sum(Order.total), 0))
                              .where(Order.status == "paid")).one()


def save_product(data, product=None):
    try:
        name, sku = str(data["name"]).strip(), str(data["sku"]).strip()
        price = Decimal(str(data["price"]))
        stock, category_id = int(str(data["stock"])), int(data["category_id"])
        old = Decimal(str(data["old_price"])) if data.get("old_price") else None
        if not name or len(name) > 160 or not sku or len(sku) > 64 or not price.is_finite() or price < 0 or price > 9999999999 or stock < 0 or (old is not None and (not old.is_finite() or old < price or old > 9999999999)):
            raise ValueError
        if not db.session.get(Category, category_id):
            raise ValueError
    except (KeyError, ValueError, ArithmeticError, TypeError):
        raise DomainError("Invalid product fields.")
    product = product or Product()
    product.name, product.sku, product.price, product.stock = name, sku, price, stock
    product.category_id, product.old_price = category_id, old
    product.description = str(data.get("description", ""))[:5000]
    product.icon = str(data.get("icon") or "📦")[:24]
    product.highlight = str(data.get("highlight") or "")[:30]
    product.active = str(data.get("active", "true")).lower() in ("true", "1", "on")
    db.session.add(product)
    db.session.commit()
    return product


def revenue_by_day():
    from datetime import datetime, timezone, timedelta
    since = datetime.now(timezone.utc) - timedelta(days=30)
    day = func.date(Order.created_at)
    return db.session.execute(select(day, func.count(Order.id), func.sum(Order.total))
        .where(Order.status == "paid", Order.created_at >= since)
        .group_by(day).order_by(day)).all()


from functools import wraps
from flask import g, request, redirect, url_for, session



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


from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from flask import g, request, session, redirect, url_for, render_template, flash
from sqlalchemy import select






_attempts = defaultdict(deque)
_lock = Lock()


def authenticate(email, password):
    key = request.remote_addr or "unknown"
    with _lock:
        q = _attempts[key]
        stamp = monotonic()
        while q and stamp - q[0] > 900:
            q.popleft()
        if len(q) >= 10:
            raise DomainError("Too many login attempts. Try again later.", 429)
        q.append(stamp)
    user = user_by_email(email.strip().lower())
    if len(password) > 128 or not user or not user.check_password(password):
        raise DomainError("Wrong email or password.", 401)
    with _lock:
        _attempts.pop(key, None)
    session.clear()
    session["user_id"] = user.id
    return user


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
                authenticate(request.form.get("email", ""), request.form.get("password", ""))
                return redirect(url_for("dashboard"))
            except DomainError as e:
                msg = str(e)
        return render_template("login.html", title="Login", msg=msg)

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        msg = ""
        if request.method == "POST":
            try:
                if request.form.get("password") != request.form.get("confirm"):
                    raise DomainError("Passwords do not match.")
                register(request.form.get("name", ""), request.form.get("email", ""), request.form.get("password", ""))
                return redirect(url_for("login"))
            except DomainError as e:
                db.session.rollback()
                msg = str(e)
        return render_template("signup.html", title="Sign up", msg=msg)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        page = max(request.args.get("page", 1, type=int), 1)
        category = request.args.get("category", type=int)
        q = request.args.get("q", "")[:100]
        result = catalog(q, category, page, deals=request.args.get("deals") == "1")
        cart = cart_for(g.user.id)
        cart_quantities = {item.product_id: item.quantity for item in cart.items} if cart else {}
        return render_template("dashboard.html", title="Dashboard", name=g.user.name, result=result,
                               categories=db.session.scalars(select(Category).order_by(Category.name)).all(),
                               cart_quantities=cart_quantities, q=q, category=category,
                               deals=request.args.get("deals") == "1")

    @app.post("/cart/<action>/<int:product_id>")
    @login_required
    def cart_action(action, product_id):
        if action not in ("add", "decrease", "remove"):
            raise DomainError("Invalid cart action.")
        change_cart(g.user.id, product_id, action)
        if request.form.get("source") == "dashboard":
            dashboard_args = {key: request.args[key] for key in ("page", "q", "category", "deals") if key in request.args}
            return redirect(url_for("dashboard", **dashboard_args, _anchor=f"product-{product_id}"))
        if request.form.get("source") == "cart" or action != "add":
            return redirect(url_for("view_cart"))
        flash("Product added to cart.")
        return redirect(url_for("dashboard", _anchor=f"product-{product_id}"))

    @app.get("/cart")
    @login_required
    def view_cart():
        summary = cart_summary(cart_for(g.user.id))
        return render_template("cart.html", title="Shopping Cart", **summary)

    @app.post("/checkout")
    @login_required
    def checkout():
        order = place_order(g.user.id, request.form.get("coupon", ""), request.form.get("payment", "success"))
        return render_template("checkout.html", title="Order Confirmation", total=order.total, order=order)

    @app.get("/orders")
    @login_required
    def orders():
        result = orders_for(g.user.id, max(request.args.get("page", 1, type=int), 1))
        return render_template("orders.html", title="Order History", result=result)

    @app.get("/orders/<int:order_id>")
    @login_required
    def order_detail(order_id):
        order = db.session.get(Order, order_id)
        if not order or (order.user_id != g.user.id and g.user.role != "admin"):
            raise DomainError("Order not found.", 404)
        return render_template("order_detail.html", title="Order", order=order)

    @app.route("/admin", methods=["GET"])
    @admin_required
    def admin():
        count, total = revenue()
        products = db.paginate(select(Product).order_by(Product.id.desc()), page=max(request.args.get("page", 1, type=int), 1), per_page=20, error_out=False)
        return render_template("admin.html", title="Administration", count=count, total=total, daily=revenue_by_day(), products=products,
            categories=db.session.scalars(select(Category).order_by(Category.name)).all(),
            coupons=db.session.scalars(select(Coupon).order_by(Coupon.code)).all())

    @app.post("/admin/products")
    @admin_required
    def admin_product():
        save_product(request.form)
        return redirect(url_for("admin"))

    @app.route("/admin/products/<int:product_id>", methods=["GET", "POST"])
    @admin_required
    def edit_product(product_id):
        product = db.session.get(Product, product_id)
        if not product:
            raise DomainError("Product not found.", 404)
        if request.method == "POST":
            save_product(request.form, product)
            return redirect(url_for("admin"))
        return render_template("product_form.html", title="Edit Product", product=product,
            categories=db.session.scalars(select(Category).order_by(Category.name)).all())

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


from flask import Blueprint, g, request, jsonify, session
from flask_wtf.csrf import generate_csrf
from sqlalchemy import select






api = Blueprint("api", __name__)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise DomainError("Expected a JSON object.")
    return data


def product_json(p):
    return dict(id=p.id, sku=p.sku, name=p.name, description=p.description,
                category_id=p.category_id, price=str(p.price), old_price=str(p.old_price) if p.old_price is not None else None,
                stock=p.stock, icon=p.icon, highlight=p.highlight, active=p.active)


def order_json(o):
    return dict(id=o.id, created_at=o.created_at.isoformat(), status=o.status,
                subtotal=str(o.subtotal), discount=str(o.discount), total=str(o.total),
                coupon=o.coupon_code, payment=o.payment.status if o.payment else None,
                items=[dict(product_id=i.product_id, name=i.name, price=str(i.price), quantity=i.quantity) for i in o.items])


def save_category(data, category=None):
    name = str(data.get("name", "")).strip()
    if not name or len(name) > 100:
        raise DomainError("Invalid category name.")
    category = category or Category()
    category.name = name
    db.session.add(category)
    db.session.commit()
    return category


def save_coupon(data, coupon=None):
    code = str(data.get("code", "")).strip().upper()
    try:
        percent = int(str(data.get("percent", "")))
    except (ValueError, TypeError):
        raise DomainError("Invalid coupon percentage.")
    if not code or len(code) > 40 or not 1 <= percent <= 100:
        raise DomainError("Invalid coupon.")
    coupon = coupon or Coupon()
    coupon.code, coupon.percent = code, percent
    coupon.active = str(data.get("active", "true")).lower() in ("true", "1", "on")
    db.session.add(coupon)
    db.session.commit()
    return coupon


@api.get("/csrf")
def csrf_token():
    return jsonify(csrf_token=generate_csrf())


@api.post("/auth/register")
def register_api():
    d = body()
    user = register(str(d.get("name", "")), str(d.get("email", "")), str(d.get("password", "")))
    return jsonify(id=user.id, email=user.email, role=user.role), 201


@api.post("/auth/login")
def login_api():

    d = body()
    user = authenticate(str(d.get("email", "")), str(d.get("password", "")))
    return jsonify(id=user.id, email=user.email, role=user.role)


@api.post("/auth/logout")
@login_required
def logout_api():
    session.clear()
    return jsonify(ok=True)


@api.get("/categories")
@login_required
def categories():
    return jsonify(items=[dict(id=c.id, name=c.name) for c in db.session.scalars(select(Category).order_by(Category.name))])


@api.get("/products")
@login_required
def products():
    page = max(request.args.get("page", 1, type=int), 1)
    size = min(max(request.args.get("per_page", 12, type=int), 1), 100)
    result = catalog(request.args.get("q", "")[:100], request.args.get("category", type=int),
                     page, size, request.args.get("deals") == "1")
    return jsonify(items=[product_json(p) for p in result.items], page=page, pages=result.pages, total=result.total)


@api.get("/products/<int:product_id>")
@login_required
def product_detail(product_id):
    p = db.session.get(Product, product_id)
    if not p or not p.active:
        raise DomainError("Product not found.", 404)
    return jsonify(product_json(p))


@api.get("/cart")
@login_required
def cart():
    s = cart_summary(cart_for(g.user.id), request.args.get("coupon", ""))
    s.pop("coupon")
    return jsonify(s)


@api.post("/cart/<int:product_id>/<action>")
@login_required
def cart_change(product_id, action):
    if action not in ("add", "decrease", "remove"):
        raise DomainError("Invalid cart action.")
    change_cart(g.user.id, product_id, action)
    return jsonify(ok=True)


@api.post("/checkout")
@login_required
def checkout():
    d = body()
    order = place_order(g.user.id, str(d.get("coupon", "")), str(d.get("payment", "success")))
    return jsonify(order_json(order)), 201


@api.get("/orders")
@login_required
def orders():
    result = orders_for(g.user.id, max(request.args.get("page", 1, type=int), 1))
    return jsonify(items=[order_json(o) for o in result.items], pages=result.pages, total=result.total)


@api.get("/orders/<int:order_id>")
@login_required
def order_detail(order_id):
    o = db.session.get(Order, order_id)
    if not o or (o.user_id != g.user.id and g.user.role != "admin"):
        raise DomainError("Order not found.", 404)
    return jsonify(order_json(o))


@api.post("/admin/products")
@admin_required
def create_product():
    return jsonify(product_json(save_product(body()))), 201


@api.put("/admin/products/<int:product_id>")
@admin_required
def update_product(product_id):
    p = db.session.get(Product, product_id)
    if not p:
        raise DomainError("Product not found.", 404)
    return jsonify(product_json(save_product(body(), p)))


@api.post("/admin/categories")
@admin_required
def create_category():
    c = save_category(body())
    return jsonify(id=c.id, name=c.name), 201


@api.put("/admin/categories/<int:category_id>")
@admin_required
def update_category(category_id):
    c = db.session.get(Category, category_id)
    if not c:
        raise DomainError("Category not found.", 404)
    c = save_category(body(), c)
    return jsonify(id=c.id, name=c.name)


@api.post("/admin/coupons")
@admin_required
def create_coupon():
    c = save_coupon(body())
    return jsonify(id=c.id, code=c.code, percent=c.percent, active=c.active), 201


@api.put("/admin/coupons/<int:coupon_id>")
@admin_required
def update_coupon(coupon_id):
    c = db.session.get(Coupon, coupon_id)
    if not c:
        raise DomainError("Coupon not found.", 404)
    c = save_coupon(body(), c)
    return jsonify(id=c.id, code=c.code, percent=c.percent, active=c.active)


@api.get("/admin/revenue")
@admin_required
def analytics():
    count, total = revenue()
    return jsonify(paid_orders=count, revenue=str(total), daily=[dict(day=str(d), orders=n, revenue=str(v)) for d, n, v in revenue_by_day()])


from datetime import datetime, timezone, timedelta
from decimal import Decimal
from random import Random
from uuid import uuid4
import click
from werkzeug.security import generate_password_hash
from sqlalchemy import select



CUSTOMER_EMAIL = "test@demo.com"
ADMIN_EMAIL = "admin@demo.com"
PASSWORD = "Test@12345"


def seed(product_count, order_count):
    if db.session.scalar(select(User.id).where(User.email == CUSTOMER_EMAIL)):
        raise click.ClickException("Seed data already exists. Use a fresh database.")
    rng = Random(42)
    cats = [Category(name=n) for n in ("Audio", "Accessories", "Wearables", "Computing", "Power")]
    db.session.add_all(cats)
    db.session.flush()
    users = []
    for email, name, role in [(CUSTOMER_EMAIL, "Test User", "customer"), (ADMIN_EMAIL, "Store Admin", "admin")] + [
        (f"customer{i}@example.test", f"Customer {i}", "customer") for i in range(1, 26)]:
        u = User(email=email, name=name, role=role, password_hash=generate_password_hash(PASSWORD) if len(users) < 2 else "")
        if len(users) >= 2:
            u.password_hash = users[0].password_hash
        users.append(u)
    db.session.add_all(users)
    db.session.flush()
    db.session.add_all(Cart(user_id=u.id) for u in users)
    db.session.add_all([Coupon(code="WELCOME10", percent=10), Coupon(code="SAVE20", percent=20)])
    base = [("Wireless Headphones", "🎧", 1499, 1999, "Bestseller"),
            ("Mechanical Keyboard", "⌨️", 999, 1299, "Popular"),
            ("Wireless Mouse", "🖱️", 599, 799, "New"),
            ("Smart Watch", "⌚", 2499, 2999, "Trending"),
            ("Bluetooth Speaker", "🔊", 1299, None, None),
            ("USB-C Charger", "🔌", 799, None, None)]
    products = []
    for i in range(product_count):
        if i < len(base):
            name, icon, price, old, highlight = base[i]
        else:
            stem, icon, _, _, _ = base[i % len(base)]
            name, price, old, highlight = f"{stem} Series {i // len(base) + 1}", rng.randrange(299, 9999), None, None
        p = Product(sku=f"TECH-{i+1:06d}", name=name, icon=icon, price=Decimal(price),
                    old_price=Decimal(old) if old else None, highlight=highlight, stock=rng.randint(20, 250),
                    category_id=cats[[0, 3, 1, 2, 0, 4][i % 6]].id, description=f"{name} for everyday use.", active=True)
        products.append(p)
    db.session.add_all(products)
    db.session.flush()
    timestamp = datetime.now(timezone.utc)
    for start in range(0, order_count, 500):
        for i in range(start, min(start + 500, order_count)):
            p = rng.choice(products)
            qty = rng.randint(1, 3)
            total = p.price * qty
            o = Order(user_id=rng.choice(users).id, created_at=timestamp-timedelta(days=rng.randrange(180), minutes=rng.randrange(1440)),
                      subtotal=total, discount=0, total=total, status="paid")
            o.items.append(OrderItem(product_id=p.id, name=p.name, price=p.price, quantity=qty))
            o.payment = Payment(reference=uuid4().hex, amount=total, status="succeeded")
            db.session.add(o)
        db.session.flush()
    db.session.commit()


def register_commands(app):
    @app.cli.command("seed")
    @click.option("--products", type=click.IntRange(1, 10000), default=60, show_default=True)
    @click.option("--orders", type=click.IntRange(0, 10000), default=100, show_default=True)
    def seed_command(products, orders):
        """Populate a fresh database with synthetic store data."""
        seed(products, orders)
        click.echo(f"Seeded {products} products and {orders} orders.")


import json
import logging
import os
import secrets
import time
from uuid import uuid4
from flask import Flask, g, request, session, jsonify, render_template, redirect, url_for
from sqlalchemy.exc import IntegrityError
from flask_wtf.csrf import CSRFError





class JsonFormatter(logging.Formatter):
    def format(self, record):
        return json.dumps({"time": self.formatTime(record), "level": record.levelname,
                           "event": record.getMessage(), **getattr(record, "fields", {})})


def create_app(config=None):
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.environ.get("DATABASE_URL", "postgresql+psycopg://techstore:techstore@localhost:5432/techstore"),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SECURE_COOKIES") == "1",
        MAX_CONTENT_LENGTH=1024 * 1024,
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
    )
    if config:
        app.config.update(config)
    app.jinja_loader = ChoiceLoader([app.jinja_loader, DictLoader(EXTRA_TEMPLATES)])
    db.init_app(app)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    app.logger.handlers = [handler]
    app.logger.setLevel(logging.INFO)

    @app.before_request
    def identify():
        g.request_id = uuid4().hex
        g.started = time.monotonic()
        g.user = db.session.get(User, session["user_id"]) if session.get("user_id") else None

    csrf.init_app(app)

    @app.after_request
    def log_request(response):
        response.headers["X-Request-ID"] = g.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if not request.path.startswith("/static/"):
            app.logger.info("http_request", extra={"fields": {"request_id": g.request_id,
                "method": request.method, "path": request.path, "status": response.status_code,
                "duration_ms": round((time.monotonic()-g.started)*1000, 2)}})
        return response

    def error_response(message, status):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify(error=message), status
        return render_template("error.html", title="Request error", message=message), status

    @app.errorhandler(DomainError)
    def domain_error(error):
        return error_response(str(error), error.status)

    @app.errorhandler(IntegrityError)
    def conflict(error):
        return error_response("A record conflicts with existing data.", 409)

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        return error_response("Invalid or expired form token. Refresh and try again.", 400)

    @app.errorhandler(404)
    def missing(error):
        return error_response("Page not found.", 404)




    register_routes(app)
    app.register_blueprint(api, url_prefix="/api")
    register_commands(app)
    return app

from jinja2 import ChoiceLoader, DictLoader
from pathlib import Path
import tempfile
from alembic import command
from alembic.config import Config

EXTRA_TEMPLATES = {'admin.html': '{% extends "base.html" %}{% block content %}<h1>Store Administration</h1>\n<div class="summary"><h2>Revenue analytics</h2><p>Paid orders: <strong>{{ count }}</strong></p><p>Revenue: <strong>₹{{ "{:,.2f}".format(total) }}</strong></p><details><summary>Last 30 days</summary>{% for day, n, amount in daily %}<p>{{ day }} · {{ n }} orders · ₹{{ amount }}</p>{% else %}<p>No recent orders.</p>{% endfor %}</details></div>\n<div class="summary"><h2>Products</h2><details><summary>Add product</summary>\n<form method="post" action="{{ url_for(\'admin_product\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}">\n{% for field in [\'name\',\'sku\',\'price\',\'old_price\',\'stock\',\'description\',\'icon\',\'highlight\'] %}<label>{{ field|replace(\'_\',\' \')|title }}<input name="{{ field }}" {% if field in [\'name\',\'sku\',\'price\',\'stock\'] %}required{% endif %}></label>{% endfor %}\n<label>Category<select name="category_id">{% for c in categories %}<option value="{{ c.id }}">{{ c.name }}</option>{% endfor %}</select></label><button>Create Product</button></form></details>\n{% for p in products.items %}<p><a href="{{ url_for(\'edit_product\', product_id=p.id) }}">{{ p.name }}</a> · {{ p.sku }} · Stock {{ p.stock }} · {{ \'Active\' if p.active else \'Inactive\' }}</p>{% endfor %}\n<div class="pagination">{% if products.has_prev %}<a href="?page={{ products.prev_num }}">Previous</a>{% endif %} Page {{ products.page }} {% if products.has_next %}<a href="?page={{ products.next_num }}">Next</a>{% endif %}</div></div>\n<div class="summary"><h2>Categories</h2>{% for c in categories %}<span>{{ c.name }} · </span>{% endfor %}\n<form method="post" action="{{ url_for(\'admin_category\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><label>Name<input name="name" required></label><button>Add Category</button></form></div>\n<div class="summary"><h2>Coupons</h2>{% for c in coupons %}<p>{{ c.code }} · {{ c.percent }}% · {{ \'Active\' if c.active else \'Inactive\' }}</p>{% endfor %}\n<form method="post" action="{{ url_for(\'admin_coupon\') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><label>Code<input name="code" required></label><label>Percent<input name="percent" type="number" min="1" max="100" required></label><button>Add Coupon</button></form></div>\n{% endblock %}', 'orders.html': '{% extends "base.html" %}{% block content %}<h1>Order History</h1><div class="summary">\n{% for o in result.items %}<p><a href="{{ url_for(\'order_detail\', order_id=o.id) }}">Order #{{ o.id }}</a> · {{ o.created_at.date() }} · ₹{{ "{:,.2f}".format(o.total) }} · {{ o.status }}</p>\n{% else %}<p>No orders yet.</p>{% endfor %}</div>\n<div class="pagination">{% if result.has_prev %}<a href="?page={{ result.prev_num }}">← Previous</a>{% endif %} Page {{ result.page }} {% if result.has_next %}<a href="?page={{ result.next_num }}">Next →</a>{% endif %}</div>{% endblock %}', 'product_form.html': '{% extends "base.html" %}{% block content %}<h1>{{ \'Edit Product\' if product else \'New Product\' }}</h1>\n<div class="summary"><form method="post" action="{{ url_for(\'edit_product\', product_id=product.id) if product else url_for(\'admin_product\') }}">\n<input type="hidden" name="csrf_token" value="{{ csrf_token() }}">\n{% for field in [\'name\',\'sku\',\'price\',\'old_price\',\'stock\',\'description\',\'icon\',\'highlight\'] %}\n<label>{{ field|replace(\'_\',\' \')|title }}<input name="{{ field }}" value="{{ (product|attr(field)) if product and (product|attr(field)) is not none else \'\' }}" {% if field in [\'name\',\'sku\',\'price\',\'stock\'] %}required{% endif %}></label>\n{% endfor %}\n<label>Category<select name="category_id">{% for c in categories %}<option value="{{ c.id }}" {% if product and product.category_id == c.id %}selected{% endif %}>{{ c.name }}</option>{% endfor %}</select></label>\n<label>Active<select name="active"><option value="true">Yes</option><option value="false" {% if product and not product.active %}selected{% endif %}>No</option></select></label>\n<button>Save Product</button></form></div>{% endblock %}', 'order_detail.html': '{% extends "base.html" %}{% block content %}<h1>Order #{{ order.id }}</h1><div class="summary">\n<p>{{ order.created_at }} · {{ order.status }}</p>{% for i in order.items %}<p>{{ i.name }} × {{ i.quantity }} · ₹{{ "{:,.2f}".format(i.price * i.quantity) }}</p>{% endfor %}\n<p>Subtotal ₹{{ order.subtotal }} · Discount ₹{{ order.discount }}</p><h2>Total ₹{{ order.total }}</h2>\n<p>Payment: {{ order.payment.status if order.payment else \'none\' }}</p></div><a href="{{ url_for(\'orders\') }}">Order history</a>{% endblock %}', 'error.html': '{% extends "base.html" %}{% block content %}<div class="empty-cart"><h1>Request error</h1><p>{{ message }}</p><a href="{{ url_for(\'dashboard\') if current_user else url_for(\'login\') }}">Return to store</a></div>{% endblock %}'}
INITIAL_REVISION = '""" initial """\nfrom alembic import op\nimport sqlalchemy as sa\n\n\nrevision = \'d1c8add020db\'\ndown_revision = None\nbranch_labels = None\ndepends_on = None\n\ndef upgrade():\n    # ### commands auto generated by Alembic - please adjust! ###\n    op.create_table(\'categories\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'name\', sa.String(length=100), nullable=False),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'name\')\n    )\n    op.create_table(\'coupons\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'code\', sa.String(length=40), nullable=False),\n    sa.Column(\'percent\', sa.Integer(), nullable=False),\n    sa.Column(\'active\', sa.Boolean(), nullable=False),\n    sa.CheckConstraint(\'percent > 0 AND percent <= 100\', name=\'ck_coupon_percent\'),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'code\')\n    )\n    op.create_table(\'users\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'name\', sa.String(length=120), nullable=False),\n    sa.Column(\'email\', sa.String(length=254), nullable=False),\n    sa.Column(\'password_hash\', sa.String(length=256), nullable=False),\n    sa.Column(\'role\', sa.String(length=20), nullable=False),\n    sa.Column(\'created_at\', sa.DateTime(timezone=True), nullable=False),\n    sa.CheckConstraint("role IN (\'customer\', \'admin\')", name=\'ck_user_role\'),\n    sa.PrimaryKeyConstraint(\'id\')\n    )\n    op.create_index(op.f(\'ix_users_email\'), \'users\', [\'email\'], unique=True)\n    op.create_table(\'carts\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'user_id\', sa.Integer(), nullable=False),\n    sa.ForeignKeyConstraint([\'user_id\'], [\'users.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'user_id\')\n    )\n    op.create_table(\'orders\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'user_id\', sa.Integer(), nullable=False),\n    sa.Column(\'created_at\', sa.DateTime(timezone=True), nullable=False),\n    sa.Column(\'subtotal\', sa.Numeric(precision=14, scale=2), nullable=False),\n    sa.Column(\'discount\', sa.Numeric(precision=14, scale=2), nullable=False),\n    sa.Column(\'total\', sa.Numeric(precision=14, scale=2), nullable=False),\n    sa.Column(\'coupon_code\', sa.String(length=40), nullable=True),\n    sa.Column(\'status\', sa.String(length=20), nullable=False),\n    sa.ForeignKeyConstraint([\'user_id\'], [\'users.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\')\n    )\n    op.create_index(op.f(\'ix_orders_created_at\'), \'orders\', [\'created_at\'], unique=False)\n    op.create_index(op.f(\'ix_orders_user_id\'), \'orders\', [\'user_id\'], unique=False)\n    op.create_table(\'products\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'sku\', sa.String(length=64), nullable=False),\n    sa.Column(\'name\', sa.String(length=160), nullable=False),\n    sa.Column(\'description\', sa.Text(), nullable=False),\n    sa.Column(\'category_id\', sa.Integer(), nullable=False),\n    sa.Column(\'price\', sa.Numeric(precision=12, scale=2), nullable=False),\n    sa.Column(\'old_price\', sa.Numeric(precision=12, scale=2), nullable=True),\n    sa.Column(\'stock\', sa.Integer(), nullable=False),\n    sa.Column(\'icon\', sa.String(length=24), nullable=False),\n    sa.Column(\'highlight\', sa.String(length=30), nullable=True),\n    sa.Column(\'active\', sa.Boolean(), nullable=False),\n    sa.CheckConstraint(\'price >= 0 AND stock >= 0\', name=\'ck_product_values\'),\n    sa.ForeignKeyConstraint([\'category_id\'], [\'categories.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'sku\')\n    )\n    op.create_index(op.f(\'ix_products_category_id\'), \'products\', [\'category_id\'], unique=False)\n    op.create_index(op.f(\'ix_products_name\'), \'products\', [\'name\'], unique=False)\n    op.create_table(\'cart_items\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'cart_id\', sa.Integer(), nullable=False),\n    sa.Column(\'product_id\', sa.Integer(), nullable=False),\n    sa.Column(\'quantity\', sa.Integer(), nullable=False),\n    sa.CheckConstraint(\'quantity > 0\', name=\'ck_cart_quantity\'),\n    sa.ForeignKeyConstraint([\'cart_id\'], [\'carts.id\'], ),\n    sa.ForeignKeyConstraint([\'product_id\'], [\'products.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'cart_id\', \'product_id\')\n    )\n    op.create_table(\'order_items\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'order_id\', sa.Integer(), nullable=False),\n    sa.Column(\'product_id\', sa.Integer(), nullable=False),\n    sa.Column(\'name\', sa.String(length=160), nullable=False),\n    sa.Column(\'price\', sa.Numeric(precision=12, scale=2), nullable=False),\n    sa.Column(\'quantity\', sa.Integer(), nullable=False),\n    sa.ForeignKeyConstraint([\'order_id\'], [\'orders.id\'], ),\n    sa.ForeignKeyConstraint([\'product_id\'], [\'products.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\')\n    )\n    op.create_index(op.f(\'ix_order_items_order_id\'), \'order_items\', [\'order_id\'], unique=False)\n    op.create_table(\'payments\',\n    sa.Column(\'id\', sa.Integer(), nullable=False),\n    sa.Column(\'order_id\', sa.Integer(), nullable=False),\n    sa.Column(\'reference\', sa.String(length=64), nullable=False),\n    sa.Column(\'amount\', sa.Numeric(precision=14, scale=2), nullable=False),\n    sa.Column(\'status\', sa.String(length=20), nullable=False),\n    sa.ForeignKeyConstraint([\'order_id\'], [\'orders.id\'], ),\n    sa.PrimaryKeyConstraint(\'id\'),\n    sa.UniqueConstraint(\'order_id\'),\n    sa.UniqueConstraint(\'reference\')\n    )\n    # ### end Alembic commands ###\n\ndef downgrade():\n    # ### commands auto generated by Alembic - please adjust! ###\n    op.drop_table(\'payments\')\n    op.drop_index(op.f(\'ix_order_items_order_id\'), table_name=\'order_items\')\n    op.drop_table(\'order_items\')\n    op.drop_table(\'cart_items\')\n    op.drop_index(op.f(\'ix_products_name\'), table_name=\'products\')\n    op.drop_index(op.f(\'ix_products_category_id\'), table_name=\'products\')\n    op.drop_table(\'products\')\n    op.drop_index(op.f(\'ix_orders_user_id\'), table_name=\'orders\')\n    op.drop_index(op.f(\'ix_orders_created_at\'), table_name=\'orders\')\n    op.drop_table(\'orders\')\n    op.drop_table(\'carts\')\n    op.drop_index(op.f(\'ix_users_email\'), table_name=\'users\')\n    op.drop_table(\'users\')\n    op.drop_table(\'coupons\')\n    op.drop_table(\'categories\')\n    # ### end Alembic commands ###\n'
COMPOSE_CONFIG = 'services:\n  db:\n    image: postgres:16\n    environment:\n      POSTGRES_DB: techstore\n      POSTGRES_USER: techstore\n      POSTGRES_PASSWORD: techstore\n    volumes:\n      - postgres_data:/var/lib/postgresql/data\n    healthcheck:\n      test: ["CMD-SHELL", "pg_isready -U techstore -d techstore"]\n      interval: 3s\n      timeout: 3s\n      retries: 20\n  web:\n    image: python:3.12-slim\n    working_dir: /app\n    volumes:\n      - .:/app\n    ports:\n      - "5010:5010"\n    environment:\n      DATABASE_URL: postgresql+psycopg://techstore:techstore@db:5432/techstore\n      SECRET_KEY: ${SECRET_KEY:-local-compose-demo-change-me}\n    depends_on:\n      db:\n        condition: service_healthy\n    command: sh -c "pip install -r requirements.txt && flask --app app db-upgrade && exec gunicorn --bind 0.0.0.0:5010 --workers 2 --access-logfile - app:app"\nvolumes:\n  postgres_data:\n'

MIGRATION_ENV = '''from alembic import context
config = context.config
connection = config.attributes["connection"]
context.configure(connection=connection)
with context.begin_transaction():
    context.run_migrations()
'''


def upgrade_database():
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        (path / "versions").mkdir()
        (path / "env.py").write_text(MIGRATION_ENV)
        (path / "versions" / "initial.py").write_text(INITIAL_REVISION)
        config = Config()
        config.set_main_option("script_location", directory)
        with db.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")


def register_workspace_commands(application):
    @application.cli.command("db-upgrade")
    def upgrade_command():
        upgrade_database()

    @application.cli.command("compose-config")
    def compose_command():
        click.echo(COMPOSE_CONFIG)


app = create_app()
register_workspace_commands(app)


# Run with pytest app.py
import pytest


@pytest.fixture
def store_app():
    store_app = create_app({"TESTING": True, "SECRET_KEY": "test-secret", "WTF_CSRF_ENABLED": False,
                      "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with store_app.app_context():
        db.create_all()
        for email, role in [("customer@example.test", "customer"), ("admin@example.test", "admin"),
                            ("other@example.test", "customer")]:
            u = User(name=role, email=email, role=role)
            u.set_password("password123")
            db.session.add(u)
            db.session.flush()
            db.session.add(Cart(user_id=u.id))
        c = Category(name="Audio")
        db.session.add(c)
        db.session.flush()
        db.session.add(Product(sku="A1", name="Headphones", category_id=c.id, price=100, stock=3))
        db.session.add(Coupon(code="SAVE10", percent=10))
        db.session.commit()
    yield store_app
    with store_app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(store_app):
    return store_app.test_client()


def login(client, email="customer@example.test"):
    return client.post("/api/auth/login", json={"email": email, "password": "password123"})




def test_auth_and_roles(client):
    assert client.get("/api/products").status_code == 401
    assert client.post("/api/auth/login", json={"email":"customer@example.test","password":"wrong"}).status_code == 401
    assert login(client).status_code == 200
    assert client.get("/admin").status_code == 403
    assert client.post("/api/admin/categories", json={"name":"No"}).status_code == 403
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/cart").status_code == 302


def test_catalog_search_filter_and_pages(client):
    login(client)
    r = client.get("/api/products?q=head&category=1&per_page=1")
    assert r.json["total"] == 1
    assert r.json["items"][0]["sku"] == "A1"
    assert client.get("/api/products?q=missing").json["total"] == 0
    assert client.get("/dashboard").status_code == 200


def test_checkout_atomic_and_history(store_app, client):
    login(client)
    for _ in range(2):
        assert client.post("/api/cart/1/add").status_code == 200
    assert client.post("/api/checkout", json={"coupon":"BAD"}).status_code == 400
    assert client.post("/api/checkout", json={"payment":"decline"}).status_code == 402
    with store_app.app_context():
        assert db.session.get(Product, 1).stock == 3
        assert db.session.query(Order).count() == 0
        assert db.session.query(CartItem).count() == 1
    r = client.post("/api/checkout", json={"coupon":"save10"})
    assert r.status_code == 201
    assert r.json["total"] == "180.00"
    oid = r.json["id"]
    assert client.get("/api/orders").json["total"] == 1
    assert client.get(f"/orders/{oid}").status_code == 200
    assert client.post("/api/checkout", json={}).status_code == 400
    with store_app.app_context():
        assert db.session.get(Product, 1).stock == 1
    client.post("/api/auth/logout")
    login(client, "other@example.test")
    assert client.get(f"/api/orders/{oid}").status_code == 404


def test_stock_and_admin_analytics(store_app, client):
    login(client)
    for _ in range(3):
        assert client.post("/api/cart/1/add").status_code == 200
    assert client.post("/api/cart/1/add").status_code == 409
    assert client.post("/api/checkout", json={}).status_code == 201
    client.post("/api/auth/logout")
    login(client, "admin@example.test")
    assert client.get("/api/admin/revenue").json["revenue"] == "300.00"
    assert client.get("/admin").status_code == 200
    assert client.post("/api/admin/categories", json={"name":"Computing"}).status_code == 201
    assert client.post("/api/admin/products", json={"name":"Keyboard","sku":"K1","price":"50","stock":5,"category_id":2}).status_code == 201


def test_registration_and_csrf(store_app, client):
    r = client.post("/api/auth/register", json={"name":"New","email":"new@example.test","password":"password123","role":"admin"})
    assert r.status_code == 201 and r.json["role"] == "customer"
    secure = create_secure_app()
    with secure.app_context():
        db.create_all()
    with secure.test_client() as c:
        assert c.post("/api/auth/login", json={}).status_code == 400
        token = c.get("/api/csrf").json["csrf_token"]
        assert c.post("/api/auth/login", json={}, headers={"X-CSRFToken":token}).status_code == 401


def create_secure_app():
    return create_app({"TESTING":True, "SECRET_KEY":"test", "SQLALCHEMY_DATABASE_URI":"sqlite:///:memory:"})




def test_storefront_pages(client):
    assert client.get("/").status_code == 200
    assert client.get("/signup").status_code == 200
    login(client)
    assert client.get("/dashboard?category=1").status_code == 200
    assert client.post("/cart/add/1").status_code == 302
    assert client.get("/cart").status_code == 200
    assert client.post("/checkout", data={"coupon":"SAVE10"}).status_code == 200
    assert client.get("/orders").status_code == 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5010, debug=False)
