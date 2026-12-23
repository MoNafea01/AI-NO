"""Async database access for accounts."""

from sqlalchemy import select

from app.db.sql.models import User
from app.db.sql.repositories.base import BaseRepository

from .models import Account


class AccountRepository(BaseRepository[Account]):
    model = Account

    async def create(self, **values) -> Account:
        """Add an account, and the user who will own its projects."""
        async with self.session_factory() as session:
            user = User()
            session.add(user)
            await session.flush()
            account = Account(id=user.id, **values)
            session.add(account)
            await session.commit()
            await session.refresh(account)
            return account

    async def get_by_email(self, email: str) -> Account | None:
        async with self.session_factory() as session:
            result = await session.execute(select(Account).where(Account.email == email))
            return result.scalar_one_or_none()
