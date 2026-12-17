# asu-s-sdk 0.3.19: asu_s_sdk/utils/django/models/base.py
from datetime import datetime
from typing import ClassVar
from uuid import UUID

from django.db import models

class BaseModel(models.Model):
    id: models.UUIDField[UUID, UUID]
    created_at: models.DateTimeField[datetime, datetime]
    updated_at: models.DateTimeField[datetime, datetime]

    class Meta:
        abstract: ClassVar[bool]
