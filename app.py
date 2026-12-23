import time

from werkzeug.security import generate_password_hash, check_password_hash

from flask import Flask, request, redirect, session, url_for, render_template

app = Flask(__name__)

app.secret_key = "practice-only-key"

USERS = {
    "test@demo.com": {
        "name": "Test User",
        "password": generate_password_hash("Test@12345")
    }
}

PRODUCTS = {
    "1": {"name": "Wireless Headphones", "price": 1499, "old_price": 1999, "discount": 25, "highlight": "Bestseller", "icon": "🎧"},
    "2": {"name": "Mechanical Keyboard", "price": 999, "old_price": 1299, "discount": 23, "highlight": "Popular", "icon": "⌨️"},
    "3": {"name": "Wireless Mouse", "price": 599, "old_price": 799, "discount": 25, "highlight": "New", "icon": "🖱️"},
    "4": {"name": "Smart Watch", "price": 2499, "old_price": 2999, "discount": 17, "highlight": "Trending", "icon": "⌚"},
    "5": {"name": "Bluetooth Speaker", "price": 1299, "icon": "🔊"},
    "6": {"name": "USB-C Charger", "price": 799, "icon": "🔌"}
}

def page(title, template, **data):
    return render_template(template, title=title, **data)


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

    return page("Login", 'login.html', msg=msg)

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

    return page("Sign up", 'signup.html', msg=msg)

@app.route("/dashboard")
def dashboard():

    if "user" not in session:
        return redirect(url_for("login"))

    message = session.pop("message", "")
    PRODUCTS_nee = []
    return page(
        "Dashboard",
        'dashboard.html',
        name=session.get("name", "User"),
        products=PRODUCTS_nee,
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

    return redirect(url_for("dashboard", _anchor=f"product-{product_id}"))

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

        total += subtotal

    return items, total

@app.route("/cart")
def view_cart():

    if "user" not in session:
        return redirect(url_for("login"))

    cart = session.get("cart", {})

    items, total = calculate_cart(cart)

    return page(
        "Shopping Cart",
        'cart.html',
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
        'checkout.html',
        total=total
    )

@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("login"))

if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5010,
        debug=False
    )
