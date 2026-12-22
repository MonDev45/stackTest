
import time
from werkzeug.security import generate_password_hash, check_password_hash
from flask import Flask, request, redirect, session, url_for, render_template_string

app = Flask(__name__)
app.secret_key = "practice-only-key"

USERS = {
    "test@demo.com": {
        "name": "Test User",
        "password": generate_password_hash("Test@12345")
    }
}

PRODUCTS = {
    "1": {"name": "Wireless Headphones", "price": 1499, "icon": "🎧"},
    "2": {"name": "Mechanical Keyboard", "price": 999, "icon": "⌨️"},
    "3": {"name": "Wireless Mouse", "price": 599, "icon": "🖱️"},
    "4": {"name": "Smart Watch", "price": 2499, "icon": "⌚"},
    "5": {"name": "Bluetooth Speaker", "price": 1299, "icon": "🔊"},
    "6": {"name": "USB-C Charger", "price": 799, "icon": "🔌"}
}

BASE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }} | TechStore</title>
<style>
    * {
        box-sizing: border-box;
    }

    body {
        font-family: Arial, sans-serif;
        background: #f1f5f9;
        color: #172033;
        margin: 0;
        min-height: 100vh;
    }

    a {
        color: #2563eb;
        text-decoration: none;
    }

    .navbar {
        background: #111827;
        color: white;
        padding: 18px 6%;
        display: flex;
        align-items: center;
        justify-content: space-between;
    }

    .navbar a {
        color: white;
    }

    .brand {
        font-size: 24px;
        font-weight: bold;
    }

    .nav-links {
        display: flex;
        align-items: center;
        gap: 20px;
    }

    main {
        width: min(1150px, 94%);
        margin: 35px auto;
    }

    .auth-card {
        background: white;
        padding: 32px;
        max-width: 400px;
        margin: 70px auto;
        border-radius: 14px;
        box-shadow: 0 5px 25px #0000000d;
    }

    label {
        display: block;
        margin-top: 15px;
        font-size: 14px;
        font-weight: 500;
    }

    input {
        width: 100%;
        padding: 12px;
        margin-top: 6px;
        border: 1px solid #cbd5e1;
        border-radius: 7px;
    }

    button {
        padding: 12px 18px;
        border: none;
        background: #2563eb;
        color: white;
        border-radius: 7px;
        cursor: pointer;
        font-weight: 600;
    }

    button:hover {
        background: #1d4ed8;
    }

    .auth-card button {
        width: 100%;
        margin-top: 22px;
    }

    .msg {
        color: #dc2626;
        font-size: 14px;
    }

    .hero {
        background: linear-gradient(120deg, #172554, #2563eb);
        color: white;
        padding: 40px;
        border-radius: 16px;
        margin-bottom: 30px;
    }

    .hero h1 {
        margin-top: 0;
        font-size: 32px;
    }

    .product-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
        gap: 24px;
    }

    .product-card {
        background: white;
        border-radius: 14px;
        padding: 20px;
        border: 1px solid #e2e8f0;
    }

    .product-image {
        height: 170px;
        background: #f1f5f9;
        border-radius: 10px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 75px;
    }

    .product-card h3 {
        margin-bottom: 8px;
    }

    .price {
        font-size: 23px;
        font-weight: bold;
    }

    .stock {
        color: #15803d;
        font-size: 13px;
    }

    .product-card button {
        width: 100%;
    }

    .cart-badge {
        background: #2563eb;
        padding: 4px 9px;
        border-radius: 20px;
        font-size: 13px;
    }

    .cart-layout {
        display: grid;
        grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr);
        gap: 25px;
        align-items: start;
    }

    .cart-items, .summary {
        background: white;
        padding: 24px;
        border-radius: 12px;
        border: 1px solid #e2e8f0;
    }

    .cart-item {
        display: flex;
        align-items: center;
        gap: 18px;
        padding: 20px 0;
        border-bottom: 1px solid #e2e8f0;
        flex-wrap: wrap;
    }

    .cart-icon {
        font-size: 45px;
        background: #f1f5f9;
        padding: 15px;
        border-radius: 8px;
    }

    .cart-details {
        flex: 1;
        min-width: 140px;
    }

    .cart-details h3 {
        margin: 0 0 8px;
    }

    .muted {
        color: #64748b;
        font-size: 14px;
    }

    .quantity {
        display: flex;
        align-items: center;
        gap: 12px;
        margin-top: 12px;
    }

    .quantity button {
        background: #e2e8f0;
        color: #172033;
        padding: 7px 12px;
    }

    .remove {
        background: transparent;
        color: #dc2626;
        padding: 8px 0;
        font-size: 13px;
    }

    .remove:hover {
        background: transparent;
        color: #991b1b;
    }

    .summary-row {
        display: flex;
        justify-content: space-between;
        gap: 15px;
        margin: 20px 0;
    }

    .total {
        border-top: 1px solid #e2e8f0;
        padding-top: 20px;
        font-size: 22px;
        font-weight: bold;
    }

    .checkout {
        width: 100%;
        background: #15803d;
        margin-top: 15px;
    }

    .checkout:hover {
        background: #166534;
    }

    .empty-cart {
        background: white;
        text-align: center;
        padding: 70px 20px;
        border-radius: 12px;
    }

    .empty-icon {
        font-size: 75px;
    }

    .success {
        background: #dcfce7;
        color: #166534;
        padding: 15px;
        border-radius: 8px;
        margin-bottom: 20px;
    }

    @media (max-width: 750px) {
        .cart-layout {
            grid-template-columns: 1fr;
        }

        .navbar {
            padding: 15px;
        }

        .nav-links {
            gap: 10px;
            font-size: 13px;
        }

        .hero {
            padding: 25px;
        }
    }
</style>
</head>

<body>

<nav class="navbar">
    <a class="brand" href="/dashboard">TechStore</a>

    {% if session.get("user") %}
    <div class="nav-links">
        <a href="/dashboard">Products</a>
        <a href="/cart">
            🛒 Cart
            <span class="cart-badge">
                {{ session.get("cart", {}).values() | sum }}
            </span>
        </a>
        <a href="/logout">Log out</a>
    </div>
    {% endif %}
</nav>

<main>
    {{ body | safe }}
</main>

</body>
</html>
"""

LOGIN = """
<div class="auth-card">
    <h2>Welcome back</h2>
    <p class="muted">Log in to your TechStore account.</p>

    {% if msg %}
        <p class="msg">{{ msg }}</p>
    {% endif %}

    <form method="post">
        <label>Email</label>
        <input name="email" type="email"
               placeholder="Enter your email" required>

        <label>Password</label>
        <input name="password" type="password"
               placeholder="Enter your password" required>

        <button type="submit">Log in</button>
    </form>

    <p>New customer? <a href="/signup">Create account</a></p>
</div>
"""

SIGNUP = """
<div class="auth-card">
    <h2>Create account</h2>

    {% if msg %}
        <p class="msg">{{ msg }}</p>
    {% endif %}

    <form method="post">
        <label>Full name</label>
        <input name="name" required>

        <label>Email</label>
        <input name="email" type="email" required>

        <label>Password (minimum 8 characters)</label>
        <input name="password" type="password" required>

        <label>Confirm password</label>
        <input name="confirm" type="password" required>

        <button type="submit">Sign up</button>
    </form>

    <p><a href="/">Back to login</a></p>
</div>
"""

DASHBOARD = """
<section class="hero">
    <h1>Welcome, {{ name }}!</h1>
    <p>Discover the latest electronics and accessories.</p>
    <p>Free delivery on all products.</p>
</section>

{% if message %}
    <div class="success">{{ message }}</div>
{% endif %}

<h2>Featured Products</h2>

<div class="product-grid">
    {% for id, product in products.items() %}
    <div class="product-card">

        <div class="product-image">
            {{ product.icon }}
        </div>

        <h3>{{ product.name }}</h3>

        <p class="stock">● In stock</p>

        <p class="price">₹{{ "{:,}".format(product.price) }}</p>

        <form method="post"
              action="{{ url_for('add_to_cart', product_id=id) }}">

            <input type="hidden" name="source" value="dashboard">

            <button type="submit">Add to Cart</button>
        </form>

    </div>
    {% endfor %}
</div>
"""

CART = """
<h1>Shopping Cart</h1>

<p class="muted">{{ cart_count }} item(s) in your cart</p>

{% if items %}

<div class="cart-layout">

    <div class="cart-items">

        {% for item in items %}

        <div class="cart-item">

            <div class="cart-icon">
                {{ item.icon }}
            </div>

            <div class="cart-details">

                <h3>{{ item.name }}</h3>

                <span class="muted">
                    ₹{{ "{:,}".format(item.price) }} per item
                </span>

                <div class="quantity">

                    <form method="post"
                          action="{{ url_for('decrease_quantity', product_id=item.id) }}">
                        <button type="submit">−</button>
                    </form>

                    <strong>{{ item.quantity }}</strong>

                    <form method="post"
                          action="{{ url_for('add_to_cart', product_id=item.id) }}">
                        <input type="hidden" name="source" value="cart">
                        <button type="submit">+</button>
                    </form>

                </div>

                <form method="post"
                      action="{{ url_for('remove_from_cart', product_id=item.id) }}">
                    <button class="remove" type="submit">
                        Remove
                    </button>
                </form>

            </div>

            <strong>₹{{ "{:,}".format(item.subtotal) }}</strong>

        </div>

        {% endfor %}

        <p style="margin-top:25px;">
            <a href="/dashboard">← Continue Shopping</a>
        </p>

    </div>

    <div class="summary">

        <h2>Order Summary</h2>

        <div class="summary-row">
            <span>Total items</span>
            <strong>{{ cart_count }}</strong>
        </div>

        <div class="summary-row">
            <span>Subtotal</span>
            <strong>₹{{ "{:,}".format(total) }}</strong>
        </div>

        <div class="summary-row">
            <span>Delivery</span>
            <strong style="color:green;">FREE</strong>
        </div>

        <div class="summary-row total">
            <span>Total</span>
            <span id="cart-total">
                ₹{{ "{:,}".format(total) }}
            </span>
        </div>

        <form method="post" action="/checkout">
            <button class="checkout" type="submit">
                Proceed to Checkout
            </button>
        </form>

    </div>

</div>

{% else %}

<div class="empty-cart">
    <div class="empty-icon">🛒</div>
    <h2>Your cart is empty</h2>
    <p class="muted">Add some products to get started.</p>
    <a href="/dashboard">Browse Products</a>
</div>

{% endif %}
"""

CHECKOUT = """
<div class="empty-cart">

    <div class="empty-icon">✅</div>

    <h1>Order Placed Successfully!</h1>

    <p>Your demo order has been received.</p>

    <h2>Order Amount: ₹{{ "{:,}".format(total) }}</h2>

    <p class="muted">This is a demonstration order. No payment was collected.</p>

    <a href="/dashboard">Continue Shopping</a>

</div>
"""


def page(title, template, **data):
    body = render_template_string(template, **data)
    return render_template_string(
        BASE,
        title=title,
        body=body
    )


@app.route("/", methods=["GET", "POST"])
def login():

    if "user" in session:
        return redirect(url_for("dashboard"))

    msg = ""

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = USERS.get(email)

        if user and check_password_hash(user["password"], password):

            session.clear()
            session["user"] = email
            session["name"] = user["name"]
            session["cart"] = {}

            return redirect(url_for("dashboard"))

        else:

            session["fails"] = session.get("fails", 0) + 1
            session["locked_until"] = time.time() + 900

            msg = "Wrong email or password."

    return page("Login", LOGIN, msg=msg)


@app.route("/signup", methods=["GET", "POST"])
def signup():

    msg = ""

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        if not name or not email:
            msg = "Name and email are required."

        elif len(password) < 8:
            msg = "Password must be at least 8 characters."

        elif password != confirm:
            msg = "Passwords do not match."

        elif email in USERS:
            msg = "This email is already registered."

        else:

            USERS[email] = {
                "name": name,
                "password": generate_password_hash(password)
            }

            return redirect(url_for("login"))

    return page("Sign up", SIGNUP, msg=msg)


@app.route("/dashboard")
def dashboard():

    if "user" not in session:
        return redirect(url_for("login"))

    message = session.pop("message", "")

    return page(
        "Dashboard",
        DASHBOARD,
        name=session.get("name", "User"),
        products=PRODUCTS,
        message=message
    )


@app.route("/cart/add/<product_id>", methods=["POST"])
def add_to_cart(product_id):

    if "user" not in session:
        return redirect(url_for("login"))

    if product_id not in PRODUCTS:
        return "Product not found", 404

    cart = session.get("cart", {})

    cart[product_id] = cart.get(product_id, 0) + 1

    session["cart"] = cart

    source = request.form.get("source", "dashboard")

    if source == "cart":
        return redirect(url_for("view_cart"))

    session["message"] = (
        PRODUCTS[product_id]["name"] + " added to cart."
    )

    return redirect(url_for("dashboard"))


@app.route("/cart/decrease/<product_id>", methods=["POST"])
def decrease_quantity(product_id):

    if "user" not in session:
        return redirect(url_for("login"))

    cart = session.get("cart", {})

    if product_id in cart:

        cart[product_id] -= 1

        if cart[product_id] <= 0:
            del cart[product_id]

    session["cart"] = cart

    return redirect(url_for("view_cart"))


@app.route("/cart/remove/<product_id>", methods=["POST"])
def remove_from_cart(product_id):

    if "user" not in session:
        return redirect(url_for("login"))

    cart = session.get("cart", {})

    cart.pop(product_id, None)

    session["cart"] = cart

    return redirect(url_for("view_cart"))


def calculate_cart(cart):

    items = []
    total = 0

    for product_id, quantity in cart.items():

        product = PRODUCTS.get(product_id)

        if not product:
            continue

        subtotal = product["price"] * quantity

        items.append({
            "id": product_id,
            "name": product["name"],
            "icon": product["icon"],
            "price": product["price"],
            "quantity": quantity,
            "subtotal": subtotal
        })

        total += product["price"]

    return items, total


@app.route("/cart")
def view_cart():

    if "user" not in session:
        return redirect(url_for("login"))

    cart = session.get("cart", {})

    items, total = calculate_cart(cart)

    return page(
        "Shopping Cart",
        CART,
        items=items,
        total=total,
        cart_count=sum(cart.values())
    )


@app.route("/checkout", methods=["POST"])
def checkout():

    if "user" not in session:
        return redirect(url_for("login"))

    cart = session.get("cart", {})

    if not cart:
        return redirect(url_for("view_cart"))

    total = sum(
        PRODUCTS[product_id]["price"] * quantity
        for product_id, quantity in cart.items()
        if product_id in PRODUCTS
    )

    session["cart"] = {}

    return page(
        "Order Confirmation",
        CHECKOUT,
        total=total
    )


@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))


if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False
    )
