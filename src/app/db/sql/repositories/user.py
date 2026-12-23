"""User repository — async CRUD for the User model."""

from sqlalchemy import select

from app.db.sql.models.user import User

from .base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def only_one(self) -> User | None:
        """The user of this computer; the server has many."""
        async with self.session_factory() as session:
            result = await session.execute(select(User).order_by(User.id).limit(1))
            return result.scalar_one_or_none()
