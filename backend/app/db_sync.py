from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .db import DATABASE_URL

sync_engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SyncSessionLocal = sessionmaker(bind=sync_engine, expire_on_commit=False)
