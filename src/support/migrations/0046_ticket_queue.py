"""Очередь обращения (#285, ADR-0025): существующие заполняются по типу, исполнители прежние."""

from typing import Any

from django.db import migrations, models

TECHNICAL_TYPES = ("blocking", "technical")


def fill_queue(apps: Any, schema_editor: Any) -> None:
    Ticket = apps.get_model("support", "Ticket")
    Ticket.objects.filter(type__in=TECHNICAL_TYPES).update(queue="technical")


class Migration(migrations.Migration):

    dependencies = [
        ("support", "0045_kb_module_order"),
    ]

    operations = [
        migrations.AddField(
            model_name="ticket",
            name="queue",
            field=models.CharField(
                choices=[
                    ("owner", "owner"),
                    ("technical", "technical"),
                    ("commercial", "commercial"),
                ],
                default="owner",
                max_length=16,
                verbose_name="Очередь",
            ),
        ),
        migrations.RunPython(fill_queue, migrations.RunPython.noop),
    ]
