"""The declarative base every model (app.models) is registered on; Alembic reads Base.metadata."""
from sqlalchemy.orm import declarative_base

Base = declarative_base()
