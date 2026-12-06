import asyncpg


class Database:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(
            dsn=self.dsn,
            min_size=1,
            max_size=5,
            command_timeout=30,
        )
        async with self.pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id BIGINT PRIMARY KEY,
                    public_id BIGSERIAL UNIQUE,
                    username TEXT,
                    first_name TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    is_banned BOOLEAN NOT NULL DEFAULT FALSE
                );

                CREATE TABLE IF NOT EXISTS admin_actions (
                    id BIGSERIAL PRIMARY KEY,
                    admin_id BIGINT NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS promo_codes (
                    id BIGSERIAL PRIMARY KEY,
                    code TEXT NOT NULL UNIQUE,
                    bonus_amount BIGINT NOT NULL CHECK (bonus_amount > 0),
                    max_uses BIGINT NOT NULL CHECK (max_uses > 0),
                    uses_count BIGINT NOT NULL DEFAULT 0 CHECK (uses_count >= 0),
                    is_active BOOLEAN NOT NULL DEFAULT TRUE,
                    created_by BIGINT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS referrals (
                    invited_telegram_id BIGINT PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
                    inviter_telegram_id BIGINT NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    CHECK (invited_telegram_id <> inviter_telegram_id)
                );
            """)

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    def _pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("База данных ещё не подключена.")
        return self.pool

    async def register(self, user) -> asyncpg.Record:
        pool = self._pool()
        await pool.execute(
            """
            INSERT INTO users (telegram_id, username, first_name)
            VALUES ($1, $2, $3)
            ON CONFLICT (telegram_id) DO UPDATE SET
                username = EXCLUDED.username,
                first_name = EXCLUDED.first_name
            """,
            user.id,
            user.username,
            user.first_name or "",
        )
        result = await pool.fetchrow(
            "SELECT * FROM users WHERE telegram_id = $1", user.id
        )
        if result is None:
            raise RuntimeError("Не удалось получить созданный профиль.")
        return result

    async def get(self, telegram_id: int):
        return await self._pool().fetchrow(
            "SELECT * FROM users WHERE telegram_id = $1", telegram_id
        )

    async def stats(self) -> tuple[int, int]:
        pool = self._pool()
        total = await pool.fetchval("SELECT COUNT(*) FROM users")
        banned = await pool.fetchval("SELECT COUNT(*) FROM users WHERE is_banned")
        return int(total or 0), int(banned or 0)

    async def set_banned(self, telegram_id: int, banned: bool) -> bool:
        result = await self._pool().execute(
            "UPDATE users SET is_banned = $2 WHERE telegram_id = $1",
            telegram_id,
            banned,
        )
        return result.endswith("1")

    async def log_admin_action(self, admin_id: int, action: str, details: str = "") -> None:
        await self._pool().execute(
            "INSERT INTO admin_actions (admin_id, action, details) VALUES ($1, $2, $3)",
            admin_id,
            action,
            details[:1000],
        )

    async def create_promo(self, code: str, bonus: int, max_uses: int, admin_id: int) -> None:
        await self._pool().execute(
            """
            INSERT INTO promo_codes (code, bonus_amount, max_uses, created_by)
            VALUES ($1, $2, $3, $4)
            """,
            code,
            bonus,
            max_uses,
            admin_id,
        )

    async def list_promos(self, limit: int = 20):
        return await self._pool().fetch(
            """
            SELECT code, bonus_amount, uses_count, max_uses, is_active
            FROM promo_codes ORDER BY id DESC LIMIT $1
            """,
            limit,
        )

    async def referral_count(self, telegram_id: int) -> int:
        value = await self._pool().fetchval(
            "SELECT COUNT(*) FROM referrals WHERE inviter_telegram_id = $1",
            telegram_id,
        )
        return int(value or 0)

    async def add_referral(self, inviter_id: int, invited_id: int) -> bool:
        if inviter_id == invited_id:
            return False
        result = await self._pool().execute(
            """
            INSERT INTO referrals (invited_telegram_id, inviter_telegram_id)
            VALUES ($1, $2) ON CONFLICT (invited_telegram_id) DO NOTHING
            """,
            invited_id,
            inviter_id,
        )
        return result.endswith("1")
