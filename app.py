import time
from werkzeug.security import generate_password_hash, check_password_hash
from flask import Flask, request, redirect, session, url_for, render_template_string

app = Flask(__name__)
app.secret_key = "practice-only-key"

USERS = {"test@demo.com": {"name": "Test User", "password": generate_password_hash("Test@12345")}}

BASE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title>
<style>
  body { font-family: Verdana, sans-serif; background: #e8eef2; color: #14262f;
         display: grid; place-items: center; min-height: 100vh; margin: 0; }
  main { background: #fff; padding: 32px; width: min(320px, 80vw);
         border-top: 6px solid #0f6e6a; }
  label { display: block; margin-top: 14px; font-size: 14px; }
  input { width: 100%; box-sizing: border-box; padding: 9px; margin-top: 4px; }
  button { width: 100%; margin-top: 18px; padding: 10px; border: 0;
           background: #0f6e6a; color: #fff; cursor: pointer; }
  .msg { color: #a12622; font-size: 14px; }
  a { color: #0f6e6a; }
</style>
</head>
<body><main>{{ body|safe }}</main></body>
</html>"""

LOGIN = """<h2>Log in</h2>
<p class="msg">{{ msg }}</p>
<form method="post">
  <label>Email <input name="email" type="text"></label>
  <label>Password <input name="password" type="password"></label>
  <button>Log in</button>
</form>
<p><a href="/signup">Create account</a></p>"

SIGNUP = """<h2>Create account</h2>
<p class="msg">{{ msg }}</p>
<form method="post">
  <label>Name <input name="name" required></label>
  <label>Email <input name="email" type="email" required></label>
  <label>Password (min 8 characters) <input name="password" type="password" required></label>
  <label>Confirm password <input name="confirm" type="password" required></label>
  <button>Sign up</button>
</form>
<p><a href="/">Back to login</a></p>"

DASHBOARD = """<h2>Dashboard</h2>
<p>Welcome, {{ name }}</p>
<p><a href="/logout">Log out</a></p>"""


def page(title, template, **data):
    body = render_template_string(template, **data)
    return render_template_string(BASE, title=title, body=body)


@app.route("/", methods=["GET", "POST"])
def login():
    msg = ""
    if request.method == "POST":
        email = request.form["email"].strip()  # Changed to original state
        user = USERS.get(email.lower())  # Convert email to lowercase only for lookup
        # if session.get("fails", 0) >= 3 and time.time() < session.get("locked_until", 0):
        #     msg = "Too many attempts. Try again after 15 minutes."
        if user and check_password_hash(user["password"], request.form["password"]):
            session.clear()
            session["user"] = email
            session["name"] = user["name"]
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
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        if len(password) < 8:
            msg = "Password must be at least 8 characters."
        elif password != request.form["confirm"]:
            msg = "Passwords do not match."
        elif email in USERS:
            msg = "This email is already registered."
        else:
            USERS[email] = {"name": request.form["name"], "password": generate_password_hash(password)}
            return redirect(url_for("login"))
    return page("Sign up", SIGNUP, msg=msg)


@app.route("/dashboard")
def dashboard():
    if "user" not in session:
        return redirect(url_for("login"))
    return page("Dashboard", DASHBOARD, name=session.get("name", "User"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)