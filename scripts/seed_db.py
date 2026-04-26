"""
scripts/seed_db.py — Seed the database with sample transactions for development.

Usage:
    cd backend
    python ../scripts/seed_db.py

Creates a demo user and imports all rows from datasets/sample_transactions.csv.
"""
from __future__ import annotations
import asyncio
import csv
import sys
import os
from datetime import datetime
from pathlib import Path

# Make sure backend packages are importable
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from db.session import Base
from models.user import User
from models.transaction import Transaction, TransactionType, Category
from core.config import settings
from core.security import hash_password
from services.classifier import classify_transaction


DEMO_USER = {
    "email": "demo@financecopilot.app",
    "username": "demo_user",
    "password": "demo1234",
    "full_name": "Demo User",
    "monthly_income": 85000.0,
}

CSV_PATH = Path(__file__).parent.parent / "datasets" / "sample_transactions.csv"


async def seed():
    engine = create_async_engine(settings.database_url, echo=False)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with engine.begin() as conn:
        from models import user, transaction  # noqa: F401
        await conn.run_sync(Base.metadata.create_all)

    async with factory() as session:
        # ── Create demo user ──────────────────────────────────────────────────
        from sqlalchemy import select
        existing = await session.execute(
            select(User).where(User.email == DEMO_USER["email"])
        )
        user_obj = existing.scalar_one_or_none()

        if not user_obj:
            user_obj = User(
                email=DEMO_USER["email"],
                username=DEMO_USER["username"],
                hashed_password=hash_password(DEMO_USER["password"]),
                full_name=DEMO_USER["full_name"],
                monthly_income=DEMO_USER["monthly_income"],
            )
            session.add(user_obj)
            await session.flush()
            print(f"✅ Created demo user: {DEMO_USER['email']} / {DEMO_USER['password']}")
        else:
            print(f"ℹ️  Demo user already exists: {DEMO_USER['email']}")

        # ── Import transactions from CSV ───────────────────────────────────────
        if not CSV_PATH.exists():
            print(f"⚠️  CSV not found at {CSV_PATH}, skipping transactions.")
            await session.commit()
            return

        inserted = 0
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    amount = float(row["amount"].replace(",", "").replace("₹", "").strip())
                    date   = datetime.fromisoformat(row["date"].strip())
                    desc   = row["description"].strip()
                    merch  = row.get("merchant", "").strip() or None
                    t_type = row.get("transaction_type", "debit").strip().lower()

                    if "category" in row and row["category"].strip():
                        cat = row["category"].strip()
                        try:
                            category = Category(cat)
                        except ValueError:
                            category = Category.OTHER
                        confidence = 1.0
                    else:
                        category, confidence = classify_transaction(desc, merch)

                    txn = Transaction(
                        user_id=user_obj.id,
                        date=date,
                        description=desc,
                        merchant=merch,
                        amount=amount,
                        transaction_type=TransactionType(t_type),
                        category=category,
                        ai_confidence=confidence,
                    )
                    session.add(txn)
                    inserted += 1
                except Exception as e:
                    print(f"  ⚠️  Skipped row: {row} — {e}")

        await session.commit()
        print(f"✅ Inserted {inserted} transactions.")

    await engine.dispose()
    print("\n🎉 Database seeded successfully!")
    print(f"   Login at http://localhost:3000/login")
    print(f"   Email:    {DEMO_USER['email']}")
    print(f"   Password: {DEMO_USER['password']}")


if __name__ == "__main__":
    asyncio.run(seed())
