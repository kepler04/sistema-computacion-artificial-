"""Conexión a la base de datos (Capa 5). PostgreSQL en producción; SQLite para desarrollo y pruebas."""
import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import config


class Base(DeclarativeBase):
    pass


def _crear_engine(url: str):
    if url.startswith('sqlite'):
        ruta = url.split('///', 1)[-1]
        if ruta and ruta != ':memory:':
            os.makedirs(os.path.dirname(os.path.abspath(ruta)), exist_ok=True)
        return create_engine(url, connect_args={'check_same_thread': False})
    return create_engine(url, pool_pre_ping=True)


engine = _crear_engine(config.database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def crear_tablas():
    from . import models  # noqa: F401  (registra las tablas)
    Base.metadata.create_all(engine)


@contextmanager
def sesion():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db():
    """Dependencia de FastAPI."""
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()
