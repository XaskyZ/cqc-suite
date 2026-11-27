import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("league", "0008_season_stream_url")]

    operations = [
        migrations.CreateModel(
            name="LobbyGame",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("lobby_id", models.CharField(max_length=32, unique=True)),
                ("status", models.CharField(blank=True, max_length=20)),
                ("win_camp", models.PositiveSmallIntegerField(default=0)),
                ("blue_kills", models.PositiveSmallIntegerField(default=0)),
                ("red_kills", models.PositiveSmallIntegerField(default=0)),
                ("raw", models.JSONField(blank=True, default=dict)),
                ("first_seen", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("match", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="games",
                                            to="league.leaguematch")),
            ],
            options={"ordering": ["first_seen", "pk"]},
        ),
    ]
