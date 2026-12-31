"""The app with made-up data, to look around without an API key.

    uv run python -m scripts.demo      # http://127.0.0.1:8000, login demo / demo

The database is data/demo.db, made anew on every start. Your own data isn't touched.
"""

import os
import random
import shutil
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = "data/demo.db"
UPLOAD_DIR = "data/demo-uploads"
MONTHS = 8
CHALLENGE = "Развлечения"

# store, category, days between visits, [(line, product, price)]
HABITS = [
    ("Fresh Market", "Продукты", 4, [
        ("Молоко 1 л", "milk", 1.65), ("Хлеб ржаной", "bread", 1.9), ("Яйца 10 шт", "eggs", 3.2),
        ("Куриное филе", "chicken breast", 7.4), ("Помидоры", "tomatoes", 2.8), ("Сыр", "cheese", 5.6),
        ("Бананы", "bananas", 1.7), ("Кофе в зёрнах", "coffee beans", 9.9), ("Йогурт", "yogurt", 2.3),
        ("Оливковое масло", "olive oil", 8.5)]),
    ("Corner Shop", "Продукты", 9, [("Вода 6×1,5 л", "water", 2.4), ("Молоко 1 л", "milk", 1.95), ("Шоколад", "chocolate", 1.8)]),
    ("Coffee Point", "Кафе/рестораны", 3, [("Капучино", "coffee to go", 3.4)]),
    ("Pizza Nova", "Кафе/рестораны", 12, [("Пицца Маргарита", "pizza", 13.5), ("Лимонад", "lemonade", 3.8)]),
    ("City Taxi", "Транспорт", 8, [("Поездка", None, 8.7)]),
    ("Fuel Stop", "Авто", 14, [("Бензин 95", "petrol", 42.0)]),
    ("Pharmacy 24", "Здоровье", 25, [("Витамин D", "vitamin d", 11.9)]),
    ("Home & Co", "Дом", 20, [("Средство для посуды", "dish soap", 3.1), ("Бумажные полотенца", "paper towels", 4.2)]),
    ("Cinema One", "Развлечения", 24, [("Билеты в кино", "cinema tickets", 18.0)]),
    ("Style Store", "Одежда", 45, [("Футболка", "t-shirt", 24.9)]),
]
# store, category, day of the month, price
MONTHLY = [
    ("Аренда квартиры", "Жильё/коммуналка", 1, 850.0),
    ("Mobile Plus", "Связь/интернет", 5, 19.9),
    ("Fibre Home", "Связь/интернет", 7, 34.9),
    ("Streaming Club", "Развлечения", 12, 9.99),
]


def seed(today: date) -> None:
    from app import challenges
    from app.database import SessionLocal, init_db
    from app.models import Budget, Goal, Income, LineItem, Receipt, ReceiptStatus

    init_db()
    rnd = random.Random(7)
    began = today - timedelta(days=4)
    start = (today.replace(day=1) - timedelta(days=30 * (MONTHS - 1))).replace(day=1)

    def receipt(day: date, store: str, category: str, lines: list[tuple]) -> Receipt:
        return Receipt(
            status=ReceiptStatus.PROCESSED, store_name=store, purchase_date=day, currency="EUR",
            total_amount=round(sum(price for _, _, price in lines), 2),
            items=[LineItem(description=text, amount=price, quantity=1, category=category, product=product)
                   for text, product, price in lines],
        )

    with SessionLocal() as db:
        for store, category, every, goods in HABITS:
            day = start + timedelta(days=rnd.randrange(every))
            # Nothing bought in the challenge's category since it began, or it would be lost already.
            last = began - timedelta(days=1) if category == CHALLENGE else today
            while day <= last:
                rise = 1 + 0.012 * (day - start).days / 30  # prices creep up
                some = rnd.sample(goods, rnd.randint(max(1, len(goods) // 2), len(goods)))
                db.add(receipt(day, store, category,
                               [(text, product, round(price * rise * rnd.uniform(0.95, 1.1), 2)) for text, product, price in some]))
                day += timedelta(days=max(1, every + rnd.randint(-1, 2)))
        month = start
        while month <= today:
            for store, category, on, price in MONTHLY:
                if month.replace(day=on) <= (began - timedelta(days=1) if category == CHALLENGE else today):
                    db.add(receipt(month.replace(day=on), store, category, [(store, None, price)]))
            month = (month + timedelta(days=32)).replace(day=1)
        first = f"{start:%Y-%m}"
        db.add_all([
            Budget(category="Продукты", monthly_limit=260), Budget(category="Кафе/рестораны", monthly_limit=75),
            Budget(category="Транспорт", monthly_limit=60), Income(month=first, amount=1750),
            Goal(name="Отпуск в горах", target=3000, deadline=(today + timedelta(days=150)).replace(day=1), saved_before=300, start_month=first),
        ])
        db.commit()
        challenges.start(db, "category", CHALLENGE, 14, today=began)


def main() -> None:
    for suffix in ("", "-wal", "-shm"):
        (ROOT / (DB_PATH + suffix)).unlink(missing_ok=True)
    shutil.rmtree(ROOT / UPLOAD_DIR, ignore_errors=True)
    os.environ.update(DB_PATH=DB_PATH, UPLOAD_DIR=UPLOAD_DIR, AUTH_USERNAME="demo", SECRET_KEY="demo", ANTHROPIC_API_KEY="")
    from app.auth import hash_password

    os.environ["AUTH_PASSWORD_HASH"] = hash_password("demo")
    from app.config import get_settings

    get_settings.cache_clear()
    seed(date.today())

    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    print(f"Demo: http://127.0.0.1:{port}, login demo / demo", flush=True)
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
