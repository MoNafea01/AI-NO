"""An example with a known answer, which the versions of an inference flow are tried with."""

from sqlalchemy import Column, ForeignKey, String

from app.core.ids import new_id
from app.db.sql.column_types import IdType, JsonB

from .base import SQLAlchemyBase, TimestampMixin


class InferenceExample(SQLAlchemyBase, TimestampMixin):
    """See ``services/inference/examples.py``."""

    __tablename__ = "inference_examples"

    id = Column(IdType, primary_key=True, default=new_id)
    project_id = Column(
        IdType, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # {column: value}, or null for an image, which is a file in ``core/storage.py::examples_dir``.
    row = Column(JsonB, nullable=True)
    name = Column(String(255), nullable=True)  # of the file of an image
    # Of the file that the image was made from, as in ``engine/seen.py``. Null if it is not known.
    fingerprint = Column(String(16), nullable=True)
    answer = Column(JsonB, nullable=False)  # a number, or a class as the user calls it
