"""Async database access for accounts."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.db.sql.models import User
from app.db.sql.repositories.base import BaseRepository

from .models import Account, RefreshToken

MAX_WRONG_ANSWERS = 5
BLOCKED_FOR = timedelta(hours=1)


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

    async def set_password(self, account_id: str, hashed_password: str) -> None:
        """Ends every session of the account."""
        async with self.session_factory() as session:
            account = await session.get(Account, account_id)
            account.hashed_password = hashed_password
            await session.execute(delete(RefreshToken).where(RefreshToken.account_id == account_id))
            await session.commit()

    async def answer_recovery(self, email: str, is_right, hashed_password: str) -> bool | None:
        """Set a new password if the answer is right, and end every session of the account.

        None when it may not be tried now: a few wrong answers block the account's recovery for a
        while, whatever address they come from.
        """
        now = datetime.now(timezone.utc)
        async with self.session_factory() as session:
            # Locked, so that answers sent at the same time are counted one by one.
            result = await session.execute(
                select(Account).where(Account.email == email).with_for_update()
            )
            account = result.scalar_one_or_none()
            if not account or not account.hashed_answer:
                return False
            until = account.recovery_blocked_until
            if until and until > now:
                return None
            right = is_right(account.hashed_answer)
            if right:
                account.hashed_password = hashed_password
                account.wrong_answers = 0
                account.recovery_blocked_until = None
                await session.execute(
                    delete(RefreshToken).where(RefreshToken.account_id == account.id)
                )
            else:
                account.wrong_answers += 1
                if account.wrong_answers >= MAX_WRONG_ANSWERS:
                    account.wrong_answers = 0
                    account.recovery_blocked_until = now + BLOCKED_FOR
            await session.commit()
            return right
