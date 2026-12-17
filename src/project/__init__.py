"""Django-проект консоли поддержки (связующий код)."""

from project.celery import app as celery_app

__all__ = ("celery_app",)
