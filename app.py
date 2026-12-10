
import os
import secrets
import random

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, abort
)
from flask_sqlalchemy import SQLAlchemy
from functools import wraps

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", secrets.token_hex(32)
)

database_url = os.environ.get("DATABASE_URL", "sqlite:///santa.db")

# Render иногда передаёт postgres:// вместо postgresql://
if database_url.startswith("postgres://"):
    database_url = database_url.replace(
        "postgres://", "postgresql://", 1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True
}

db = SQLAlchemy(app)

ADMIN_PASSWORD = os.environ.get(
    "ADMIN_PASSWORD", "42.03.2011.AMAMam"
)


# =========================
# МОДЕЛЬ УЧАСТНИКА
# =========================

class Participant(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    first_name = db.Column(db.String(100), nullable=False)
    last_name = db.Column(db.String(100), nullable=False)

    wishes = db.Column(db.Text, nullable=True)
    gift_link = db.Column(db.String(1000), nullable=True)

    token = db.Column(
        db.String(64), unique=True, nullable=True, index=True
    )

    assigned_to_id = db.Column(
        db.Integer,
        db.ForeignKey("participant.id"),
        nullable=True
    )

    viewed = db.Column(
        db.Boolean, default=False, nullable=False
    )


# =========================
# АДМИНСКАЯ АВТОРИЗАЦИЯ
# =========================

def admin_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))
        return func(*args, **kwargs)
    return wrapper


# =========================
# ГЛАВНАЯ СТРАНИЦА
# =========================

@app.route("/")
def index():
    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    draw_completed = any(
        p.assigned_to_id is not None for p in participants
    )

    return render_template(
        "index.html",
        participants=participants,
        draw_completed=draw_completed
    )


# =========================
# РЕГИСТРАЦИЯ
# =========================

@app.route("/participate", methods=["POST"])
def participate():

    if Participant.query.filter(
        Participant.assigned_to_id.isnot(None)
    ).first():
        flash("Регистрация уже закрыта. Жеребьёвка проведена.", "warning")
        return redirect(url_for("index"))

    first_name = request.form.get(
        "first_name", ""
    ).strip()

    last_name = request.form.get(
        "last_name", ""
    ).strip()

    wishes = request.form.get(
        "wishes", ""
    ).strip()

    gift_link = request.form.get(
        "gift_link", ""
    ).strip()

    if not first_name or not last_name:
        flash("Заполните имя и фамилию.", "danger")
        return redirect(url_for("index"))

    if len(first_name) > 100 or len(last_name) > 100:
        flash("Имя или фамилия слишком длинные.", "danger")
        return redirect(url_for("index"))

    if len(wishes) > 5000 or len(gift_link) > 1000:
        flash("Слишком большой объём данных.", "danger")
        return redirect(url_for("index"))

    participant = Participant(
        first_name=first_name,
        last_name=last_name,
        wishes=wishes,
        gift_link=gift_link
    )

    db.session.add(participant)
    db.session.commit()

    flash("Вы успешно зарегистрировались! 🎄", "success")

    return redirect(url_for("index"))


# =========================
# ПЕРСОНАЛЬНЫЙ РЕЗУЛЬТАТ
# =========================

@app.route("/result/<token>")
def result(token):

    participant = Participant.query.filter_by(
        token=token
    ).first_or_404()

    if not participant.assigned_to_id:
        abort(404)

    recipient = db.session.get(
        Participant, participant.assigned_to_id
    )

    if recipient is None:
        abort(404)

    if not participant.viewed:
        participant.viewed = True
        db.session.commit()

    return render_template(
        "result.html",
        recipient=recipient
    )


# =========================
# ВХОД АДМИНИСТРАТОРА
# =========================

@app.route("/admin", methods=["GET", "POST"])
def admin_login():

    if session.get("admin_logged_in"):
        return redirect(url_for("admin"))

    if request.method == "POST":

        password = request.form.get("password", "")

        if secrets.compare_digest(password, ADMIN_PASSWORD):
            session.clear()
            session["admin_logged_in"] = True

            return redirect(url_for("admin"))

        flash("Неверный пароль.", "danger")

    return render_template("login.html")


# =========================
# ВЫХОД АДМИНИСТРАТОРА
# =========================

@app.route("/admin/logout")
@admin_required
def admin_logout():

    session.clear()

    return redirect(url_for("admin_login"))


# =========================
# АДМИНСКАЯ ПАНЕЛЬ
# =========================

@app.route("/admin/panel")
@admin_required
def admin():

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    draw_completed = any(
        p.assigned_to_id is not None for p in participants
    )

    return render_template(
        "admin.html",
        participants=participants,
        draw_completed=draw_completed
    )


# /admin после авторизации также открывает панель
@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    return redirect(url_for("admin"))


# =========================
# ЖЕРЕБЬЁВКА
# =========================

@app.route("/admin/draw", methods=["POST"])
@admin_required
def draw():

    participants = Participant.query.order_by(
        Participant.id.asc()
    ).all()

    if len(participants) < 2:
        flash("Для жеребьёвки необходимо минимум 2 участника.", "danger")
        return redirect(url_for("admin"))

    if any(p.assigned_to_id is not None for p in participants):
        flash("Жеребьёвка уже проведена.", "warning")
        return redirect(url_for("admin"))

    shuffled = participants.copy()

    # Ищем перестановку, где никто не вытянет себя
    for _ in range(1000):
        random.shuffle(shuffled)

        if all(
            giver.id != recipient.id
            for giver, recipient in zip(participants, shuffled)
        ):
            break
    else:
        flash("Не удалось провести жеребьёвку.", "danger")
        return redirect(url_for("admin"))

    for giver, recipient in zip(participants, shuffled):
        giver.assigned_to_id = recipient.id
        giver.token = secrets.token_urlsafe(24)
        giver.viewed = False

    db.session.commit()

    flash("Жеребьёвка успешно проведена! 🎅", "success")

    return redirect(url_for("admin_links"))


# =========================
# ПЕРСОНАЛЬНЫЕ ССЫЛКИ
# =========================

@app.route("/admin/links")
@admin_required
def admin_links():

    participants = Participant.query.filter(
        Participant.assigned_to_id.isnot(None)
    ).order_by(Participant.id.asc()).all()

    return render_template(
        "admin_links.html",
        participants=participants
    )


# =========================
# СОЗДАНИЕ БАЗЫ
# =========================

with app.app_context():
    db.create_all()


# =========================
# ЗАПУСК
# =========================

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
