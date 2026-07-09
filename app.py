import sqlite3
import json
import time
import importlib.util
from pathlib import Path
from flask import Flask, request, session, jsonify, render_template

app = Flask(__name__)
app.secret_key = "instacart-demo-secret-key"

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "cache.sqlite3"
CACHE_TTL_SECONDS = 300


def _init_db():
    with sqlite3.connect(DB_PATH) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS cache (
                key        TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                ts         REAL NOT NULL
            )
            """
        )
        con.commit()


def _cache_get(store_name: str, key: str):
    full_key = f"{store_name}:{key}"
    with sqlite3.connect(DB_PATH) as con:
        row = con.execute(
            "SELECT value_json, ts FROM cache WHERE key = ?", (full_key,)
        ).fetchone()
    if not row:
        return None, False
    value_json, ts = row
    if time.time() - ts > CACHE_TTL_SECONDS:
        return None, False
    return json.loads(value_json), True


def _cache_set(store_name: str, key: str, value):
    full_key = f"{store_name}:{key}"
    value_json = json.dumps(value, ensure_ascii=False)
    with sqlite3.connect(DB_PATH) as con:
        con.execute(
            """
            INSERT INTO cache(key, value_json, ts) VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, ts=excluded.ts
            """,
            (full_key, value_json, time.time()),
        )
        con.commit()


_init_db()


def load_business_rules():
    py_path = BASE_DIR / "business-rules.py"
    if not py_path.exists():
        raise FileNotFoundError("Не найден business-rules.py.")
    spec = importlib.util.spec_from_file_location("business-rules", py_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _base_ctx(active_page, **extra):
    ctx = {
        "user_id": session.get("user_id"),
        "error": None,
        "active_page": active_page,
    }
    ctx.update(extra)
    return ctx


@app.route("/", methods=["GET"])
def index():
    startup_error = None
    if not (BASE_DIR / "business-rules.py").exists():
        startup_error = "Файл business-rules.py не найден."
    return render_template("index.html", **_base_ctx("home", error=startup_error))


@app.route("/login", methods=["POST"])
def login():
    user_id = request.form.get("user_id", "").strip()
    if not user_id.isdigit():
        return render_template(
            "index.html",
            **_base_ctx("home", user_id=None, error="user_id должен быть целым числом"),
        )
    session["user_id"] = int(user_id)
    return render_template("index.html", **_base_ctx("home"))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return render_template("index.html", **_base_ctx("home"))


# ---------- /history ----------

@app.route("/history", methods=["GET", "POST"])
def history():
    user_id = session.get("user_id")
    if not user_id:
        return render_template("history.html", **_base_ctx("history", user_id=None))

    force_refresh = request.method == "POST"
    cached_value, is_cached = (None, False) if force_refresh else _cache_get("history", user_id)

    if cached_value is not None:
        products, prompt_text, recommendation = cached_value
        return render_template(
            "history.html",
            **_base_ctx(
                "history",
                products=products,
                prompt_text=prompt_text,
                recommendation=recommendation,
                from_cache=True,
            ),
        )

    try:
        rules = load_business_rules()
        rows, is_available = rules.get_user_history(user_id)
        
        if not is_available:
            return render_template(
                "history.html",
                **_base_ctx("history", error="Сервис GetUserHistory ещё не опубликован", from_cache=None),
            )
        
        if not rows:
            return render_template(
                "history.html",
                **_base_ctx("history", error="Loginom вернул пустой список товаров", from_cache=None),
            )
        
        products_text = rules.build_products_text(rows)
        prompt_text, recommendation = rules.ask_gigachat(user_id, products_text)

        _cache_set("history", user_id, (rows, prompt_text, recommendation))
        return render_template(
            "history.html",
            **_base_ctx(
                "history",
                products=rows,
                prompt_text=prompt_text,
                recommendation=recommendation,
                from_cache=False,
            ),
        )
    except Exception as e:
        return render_template(
            "history.html",
            **_base_ctx("history", error=f"Ошибка: {e}", from_cache=None),
        )


@app.route("/api/history", methods=["POST"])
def api_history():
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Сначала авторизуйтесь"}), 403
    try:
        rules = load_business_rules()
        rows, is_available = rules.get_user_history(user_id)
        if not is_available:
            return jsonify({"error": "Сервис GetUserHistory ещё не опубликован"}), 503
        products_text = rules.build_products_text(rows)
        prompt_text, recommendation = rules.ask_gigachat(user_id, products_text)
        return jsonify({
            "user_id": user_id,
            "products": rows,
            "prompt_text": prompt_text,
            "recommendation": recommendation,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ---------- /insights ----------

@app.route("/insights", methods=["GET"])
def insights():
    user_id = session.get("user_id")
    if not user_id:
        return render_template("insights.html", **_base_ctx("insights", user_id=None))

    cached_value, is_cached = _cache_get("insights", user_id)
    if cached_value is not None:
        stats, stats_giga, forgotten, forgotten_giga, categories_chart, categories_giga, stats_avail, forg_avail, cat_avail = cached_value
        return render_template(
            "insights.html",
            **_base_ctx(
                "insights",
                stats=stats,
                stats_giga=stats_giga,
                forgotten=forgotten,
                forgotten_giga=forgotten_giga,
                categories_chart=categories_chart,
                categories_giga=categories_giga,
                stats_avail=stats_avail,
                forg_avail=forg_avail,
                cat_avail=cat_avail,
                from_cache=True,
            ),
        )

    try:
        rules = load_business_rules()

        # --- Сервис 1: GetStatistics ---
        stats_rows, stats_avail = rules.get_statistics(user_id)
        if stats_avail and stats_rows:
            stats_text = rules.build_statistics_text(stats_rows)
            stats_prompt, stats_giga = rules.ask_gigachat_about_statistics(user_id, stats_text)
        else:
            stats_giga = None

        # --- Сервис 2: GetForgottenProducts ---
        forg_rows, forg_avail = rules.get_forgotten_products(user_id)
        if forg_avail and forg_rows:
            forg_text = rules.build_forgotten_text(forg_rows)
            forg_prompt, forgotten_giga = rules.ask_gigachat_about_forgotten(user_id, forg_text)
        else:
            forgotten_giga = None

        # --- Сервис 3: GetFavoriteCategories ---
        cat_rows, cat_avail = rules.get_favorite_categories(user_id)
        if cat_avail and cat_rows:
            categories_chart = rules.build_categories_chart_data(cat_rows)
            cat_text_lines = [f"{label} — {count} заказов" for label, count in zip(categories_chart["labels"], categories_chart["data"])]
            cat_text = "\n".join(cat_text_lines) or "(нет данных)"
            cat_prompt, categories_giga = rules.ask_gigachat_about_categories(user_id, cat_text)
        else:
            categories_chart = {"labels": [], "data": []}
            categories_giga = None

        _cache_set(
            "insights",
            user_id,
            (stats_rows, stats_giga, forg_rows, forgotten_giga, categories_chart, categories_giga, stats_avail, forg_avail, cat_avail),
        )

        return render_template(
            "insights.html",
            **_base_ctx(
                "insights",
                stats=stats_rows,
                stats_giga=stats_giga,
                forgotten=forg_rows,
                forgotten_giga=forgotten_giga,
                categories_chart=categories_chart,
                categories_giga=categories_giga,
                stats_avail=stats_avail,
                forg_avail=forg_avail,
                cat_avail=cat_avail,
                from_cache=False,
            ),
        )
    except Exception as e:
        return render_template(
            "insights.html",
            **_base_ctx(
                "insights",
                stats=[],
                stats_giga=None,
                forgotten=[],
                forgotten_giga=None,
                categories_chart={"labels": [], "data": []},
                categories_giga=None,
                stats_avail=False,
                forg_avail=False,
                cat_avail=False,
                error=f"Ошибка: {e}",
                from_cache=None,
            ),
        )


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)