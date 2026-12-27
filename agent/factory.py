"""Builds the shared objects once."""
from . import config
from .knowledge import KnowledgeBase
from .services import RestaurantService
from .store import CsvStore


def make_service(data_dir=None, now=None) -> RestaurantService:
    return RestaurantService(KnowledgeBase(config.KB_PATH), CsvStore(data_dir or config.DATA_DIR), now=now)
