import aiosqlite
from datetime import datetime, timedelta, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def today_utc_str() -> str:
    return utc_now().strftime("%Y-%m-%d")


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    async def init(self) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    full_name TEXT,
                    tariff TEXT NOT NULL DEFAULT 'free',
                    energy INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    selected_model TEXT NOT NULL DEFAULT 'gpt-6-luna',
                    daily_free_count INTEGER NOT NULL DEFAULT 0,
                    last_free_date TEXT,
                    warnings INTEGER NOT NULL DEFAULT 0,
                    is_banned INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    tariff_code TEXT NOT NULL,
                    stars INTEGER NOT NULL,
                    energy_added INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS api_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    model TEXT NOT NULL,
                    prompt_tokens INTEGER NOT NULL DEFAULT 0,
                    completion_tokens INTEGER NOT NULL DEFAULT 0,
                    cost_rub REAL NOT NULL,
                    spent_energy INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('maintenance_mode', '0')"
            )
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('low_balance_alerted', '0')"
            )
            await db.commit()

    async def get_or_create_user(
        self, user_id: int, username: str | None = None, full_name: str | None = None
    ) -> dict[str, Any]:
        now_iso = utc_now().isoformat()
        today = today_utc_str()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """
                INSERT OR IGNORE INTO users (
                    user_id, username, full_name, last_free_date, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, username, full_name, today, now_iso),
            )
            if username is not None or full_name is not None:
                await db.execute(
                    """
                    UPDATE users
                    SET username = COALESCE(?, username),
                        full_name = COALESCE(?, full_name)
                    WHERE user_id = ?
                    """,
                    (username, full_name, user_id),
                )
            await db.commit()
            async with db.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return dict(row)

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return dict(row) if row else None

    async def check_and_reset_subscription(self, user_id: int) -> dict[str, Any]:
        user = await self.get_user(user_id)
        if not user:
            return await self.get_or_create_user(user_id)

        now = utc_now()
        today = today_utc_str()
        needs_reset = False

        if user["tariff"] != "free":
            if user["energy"] <= 0:
                needs_reset = True
            elif user["expires_at"]:
                expires_dt = datetime.fromisoformat(user["expires_at"])
                if expires_dt <= now:
                    needs_reset = True

        async with aiosqlite.connect(self.db_path) as db:
            if needs_reset:
                await db.execute(
                    """
                    UPDATE users
                    SET tariff = 'free',
                        energy = 0,
                        expires_at = NULL,
                        selected_model = 'gpt-6-luna'
                    WHERE user_id = ?
                    """,
                    (user_id,),
                )
            if user["last_free_date"] != today:
                await db.execute(
                    """
                    UPDATE users
                    SET daily_free_count = 0,
                        last_free_date = ?
                    WHERE user_id = ?
                    """,
                    (today, user_id),
                )
            await db.commit()

        return await self.get_user(user_id)  # type: ignore[return-value]

    async def set_selected_model(self, user_id: int, model_id: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE users SET selected_model = ? WHERE user_id = ?",
                (model_id, user_id),
            )
            await db.commit()

    async def increment_free_usage(self, user_id: int) -> None:
        today = today_utc_str()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                UPDATE users
                SET daily_free_count = CASE
                    WHEN last_free_date = ? THEN daily_free_count + 1
                    ELSE 1
                END,
                last_free_date = ?
                WHERE user_id = ?
                """,
                (today, today, user_id),
            )
            await db.commit()

    async def deduct_energy(self, user_id: int, spent_energy: int) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT energy FROM users WHERE user_id = ?", (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                current_energy = row["energy"] if row else 0

            new_energy = max(0, current_energy - spent_energy)
            if new_energy <= 0:
                await db.execute(
                    """
                    UPDATE users
                    SET energy = 0,
                        tariff = 'free',
                        expires_at = NULL,
                        selected_model = 'gpt-6-luna'
                    WHERE user_id = ?
                    """,
                    (user_id,),
                )
            else:
                await db.execute(
                    "UPDATE users SET energy = ? WHERE user_id = ?",
                    (new_energy, user_id),
                )
            await db.commit()
            return new_energy

    async def add_warning(self, user_id: int, max_warnings: int = 3) -> tuple[int, bool]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT warnings FROM users WHERE user_id = ?", (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                warnings = (row["warnings"] if row else 0) + 1

            is_banned = warnings >= max_warnings
            await db.execute(
                "UPDATE users SET warnings = ?, is_banned = ? WHERE user_id = ?",
                (warnings, 1 if is_banned else 0, user_id),
            )
            await db.commit()
            return warnings, is_banned

    async def set_ban_status(self, user_id: int, is_banned: bool) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "UPDATE users SET is_banned = ?, warnings = CASE WHEN ? = 0 THEN 0 ELSE warnings END WHERE user_id = ?",
                (1 if is_banned else 0, 1 if is_banned else 0, user_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def save_message(self, user_id: int, role: str, content: str) -> None:
        now_iso = utc_now().isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (user_id, role, content, now_iso),
            )
            await db.commit()

    async def get_recent_messages(
        self, user_id: int, limit: int = 6
    ) -> list[dict[str, str]]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT role, content FROM (
                    SELECT id, role, content FROM messages
                    WHERE user_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                ) ORDER BY id ASC
                """,
                (user_id, limit),
            ) as cursor:
                rows = await cursor.fetchall()
                return [{"role": r["role"], "content": r["content"]} for r in rows]

    async def clear_messages(self, user_id: int) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
            await db.commit()

    async def record_payment(
        self,
        user_id: int,
        tariff_code: str,
        stars: int,
        energy_added: int,
        days: int,
    ) -> None:
        now = utc_now()
        expires_at = (now + timedelta(days=days)).isoformat()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                UPDATE users
                SET tariff = ?,
                    energy = energy + ?,
                    expires_at = ?
                WHERE user_id = ?
                """,
                (tariff_code, energy_added, expires_at, user_id),
            )
            await db.execute(
                """
                INSERT INTO payments (user_id, tariff_code, stars, energy_added, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, tariff_code, stars, energy_added, now.isoformat()),
            )
            await db.commit()

    async def grant_tariff_or_energy(
        self,
        user_id: int,
        tariff_code: str | None = None,
        energy: int = 0,
        days: int = 0,
    ) -> bool:
        user = await self.get_user(user_id)
        if not user:
            return False

        now = utc_now()
        async with aiosqlite.connect(self.db_path) as db:
            if tariff_code and days > 0:
                expires_at = (now + timedelta(days=days)).isoformat()
                await db.execute(
                    """
                    UPDATE users
                    SET tariff = ?,
                        energy = energy + ?,
                        expires_at = ?
                    WHERE user_id = ?
                    """,
                    (tariff_code, energy, expires_at, user_id),
                )
            else:
                await db.execute(
                    "UPDATE users SET energy = energy + ? WHERE user_id = ?",
                    (energy, user_id),
                )
            await db.commit()
        return True

    async def record_api_usage(
        self,
        user_id: int,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cost_rub: float,
        spent_energy: int,
    ) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO api_usage (
                    user_id, model, prompt_tokens, completion_tokens, cost_rub, spent_energy, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    cost_rub,
                    spent_energy,
                    utc_now().isoformat(),
                ),
            )
            await db.commit()

    async def get_setting(self, key: str, default: str = "0") -> str:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
            await db.commit()

    async def is_maintenance_mode(self) -> bool:
        return (await self.get_setting("maintenance_mode", "0")) == "1"

    async def set_maintenance_mode(self, enabled: bool) -> None:
        await self.set_setting("maintenance_mode", "1" if enabled else "0")

    async def get_all_user_ids(self) -> list[int]:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT user_id FROM users WHERE is_banned = 0"
            ) as cursor:
                rows = await cursor.fetchall()
                return [r[0] for r in rows]

    async def get_admin_stats(self, initial_deposit: float) -> dict[str, Any]:
        today_prefix = today_utc_str()
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row

            async with db.execute("SELECT COUNT(*) AS cnt FROM users") as c:
                total_users = (await c.fetchone())["cnt"]

            async with db.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE created_at LIKE ?",
                (f"{today_prefix}%",),
            ) as c:
                new_today = (await c.fetchone())["cnt"]

            async with db.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE tariff != 'free' AND energy > 0"
            ) as c:
                active_paid = (await c.fetchone())["cnt"]

            async with db.execute(
                "SELECT COALESCE(SUM(energy), 0) AS total_energy FROM users WHERE tariff != 'free'"
            ) as c:
                total_energy_debt = (await c.fetchone())["total_energy"]

            async with db.execute(
                "SELECT COALESCE(SUM(stars), 0) AS total_stars FROM payments"
            ) as c:
                total_stars = (await c.fetchone())["total_stars"]

            async with db.execute(
                "SELECT COALESCE(SUM(stars), 0) AS today_stars FROM payments WHERE created_at LIKE ?",
                (f"{today_prefix}%",),
            ) as c:
                today_stars = (await c.fetchone())["today_stars"]

            async with db.execute(
                "SELECT COALESCE(SUM(cost_rub), 0.0) AS total_spent FROM api_usage"
            ) as c:
                total_api_spent_rub = (await c.fetchone())["total_spent"]

            async with db.execute(
                """
                SELECT user_id, COUNT(*) AS reqs
                FROM api_usage
                WHERE created_at LIKE ?
                GROUP BY user_id
                ORDER BY reqs DESC
                LIMIT 3
                """,
                (f"{today_prefix}%",),
            ) as c:
                top_users = [dict(r) for r in await c.fetchall()]

        remaining_balance = initial_deposit - total_api_spent_rub
        return {
            "total_users": total_users,
            "new_today": new_today,
            "active_paid": active_paid,
            "total_energy_debt": total_energy_debt,
            "total_stars": total_stars,
            "today_stars": today_stars,
            "total_api_spent_rub": total_api_spent_rub,
            "remaining_balance": remaining_balance,
            "top_users": top_users,
        }
