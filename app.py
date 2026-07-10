from flask import Flask, request, session, jsonify, render_template
import importlib.util
from pathlib import Path

import cache_db

app = Flask(__name__)
app.secret_key = "instacart-demo-secret-key"
BASE_DIR = Path(__file__).parent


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


@app.route("/history", methods=["GET", "POST"])
def history():
    user_id = session.get("user_id")
    if not user_id:
        return render_template("history.html", **_base_ctx("history", user_id=None))

    cache_key = f"history:{user_id}"
    force_refresh = request.method == "POST"

    cached_value, is_cached = (None, False) if force_refresh else cache_db.get(cache_key)

    if cached_value is not None:
        products, prompt_text, recommendation = (
            cached_value["products"], cached_value["prompt_text"], cached_value["recommendation"]
        )
        return render_template(
            "history.html",
            **_base_ctx("history", products=products, prompt_text=prompt_text,
                        recommendation=recommendation, from_cache=True),
        )

    try:
        rules = load_business_rules()
        rows = rules.get_user_history(user_id)

        if not rows:
            return render_template(
                "history.html",
                **_base_ctx("history", error="Loginom вернул пустой список товаров", from_cache=None),
            )

        products_text = rules.build_products_text(rows)
        prompt_text, recommendation = rules.ask_gigachat(user_id, products_text)

        cache_db.set(cache_key, {
            "products": rows,
            "prompt_text": prompt_text,
            "recommendation": recommendation,
        })

        return render_template(
            "history.html",
            **_base_ctx("history", products=rows, prompt_text=prompt_text,
                        recommendation=recommendation, from_cache=False),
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
        rows = rules.get_user_history(user_id)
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


def _load_insight_service(cache_key, fetch_fn, message_fn, force_refresh):
    """Общая логика для одного аналитического сервиса на /insights:
    кэш → (при промахе) вызов Loginom → GigaChat-комментарий → запись в кэш.

    Каждый сервис изолирован своим try/except: если, например,
    FrequentlyCategories временно недоступен, это не должно ронять всю
    страницу — вторая карточка просто покажет отдельную ошибку.
    Возвращает dict: {"items", "message", "from_cache", "error"}.
    """
    if not force_refresh:
        cached_value, is_cached = cache_db.get(cache_key)
        if cached_value is not None:
            cached_value["from_cache"] = True
            cached_value["error"] = None
            return cached_value

    try:
        items = fetch_fn()
        message = message_fn(items)
        # ВАЖНО: ключ называется "entries", а не "items" — словарь с ключом
        # "items" ломает доступ через точку в Jinja2 (dict.items — метод,
        # он "перекрывает" dict['items'] при obj.items в шаблоне).
        result = {"entries": items, "message": message, "from_cache": False, "error": None}
        cache_db.set(cache_key, {"entries": items, "message": message})
        return result
    except Exception as e:
        return {"entries": [], "message": None, "from_cache": False, "error": f"Ошибка: {e}"}


def _load_stats_service(cache_key, fetch_fn, message_fn, force_refresh):
    """Та же логика, что в _load_insight_service, но для UserStatistics —
    сервис возвращает не список позиций, а один словарь сводных метрик,
    поэтому ключ результата называется "stats", а не "entries"."""
    if not force_refresh:
        cached_value, is_cached = cache_db.get(cache_key)
        if cached_value is not None:
            cached_value["from_cache"] = True
            cached_value["error"] = None
            return cached_value

    try:
        stats = fetch_fn()
        message = message_fn(stats)
        result = {"stats": stats, "message": message, "from_cache": False, "error": None}
        cache_db.set(cache_key, {"stats": stats, "message": message})
        return result
    except Exception as e:
        return {"stats": {}, "message": None, "from_cache": False, "error": f"Ошибка: {e}"}


@app.route("/insights", methods=["GET", "POST"])
def insights():
    user_id = session.get("user_id")
    if not user_id:
        return render_template("insights.html", **_base_ctx("insights", user_id=None))

    force_refresh = request.method == "POST"

    # Безопасное значение по умолчанию для всех карточек: если оно не будет
    # перезаписано ниже, шаблон должен суметь отрендериться без Jinja-ошибки
    # UndefinedError (frequently_ordered.error и т.п. обязаны существовать).
    empty_service = {"entries": [], "message": None, "from_cache": False, "error": None}
    empty_stats = {"stats": {}, "message": None, "from_cache": False, "error": None}

    try:
        rules = load_business_rules()
    except Exception as e:
        # ВАЖНО (был баг): раньше сюда не передавались frequently_ordered /
        # frequently_categories, и шаблон падал с UndefinedError → 500,
        # то есть сама обработка ошибки приводила к падению страницы.
        return render_template(
            "insights.html",
            **_base_ctx(
                "insights",
                error=f"Ошибка: {e}",
                frequently_ordered={**empty_service, "error": f"Ошибка: {e}"},
                frequently_categories={**empty_service, "error": f"Ошибка: {e}"},
                user_statistics={**empty_stats, "error": f"Ошибка: {e}"},
            ),
        )

    frequently_ordered = _load_insight_service(
        f"insights:frequently_ordered:{user_id}",
        fetch_fn=lambda: rules.get_frequently_ordered(user_id),
        message_fn=rules.ask_gigachat_frequently_ordered,
        force_refresh=force_refresh,
    )

    frequently_categories = _load_insight_service(
        f"insights:frequently_categories:{user_id}",
        fetch_fn=lambda: rules.get_frequently_categories(user_id),
        message_fn=rules.ask_gigachat_frequently_categories,
        force_refresh=force_refresh,
    )

    user_statistics = _load_stats_service(
        f"insights:user_statistics:{user_id}",
        fetch_fn=lambda: rules.get_user_statistics(user_id),
        message_fn=rules.ask_gigachat_user_statistics,
        force_refresh=force_refresh,
    )

    return render_template(
        "insights.html",
        **_base_ctx(
            "insights",
            frequently_ordered=frequently_ordered,
            frequently_categories=frequently_categories,
            user_statistics=user_statistics,
        ),
    )


if __name__ == '__main__':
    import os
    port = int(os.environ.get('PORT', 8000))
    app.run(host='0.0.0.0', port=port)
