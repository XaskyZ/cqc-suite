from django.db import migrations, models

TIKTOK_LIVE = "https://www.tiktok.com/@closequarterscombat_mlbb/live"


def set_stream(apps, schema_editor):
    apps.get_model("league", "Season").objects.filter(is_active=True, stream_url="").update(stream_url=TIKTOK_LIVE)


class Migration(migrations.Migration):
    dependencies = [("league", "0007_paragon_logo")]

    operations = [
        migrations.AddField(model_name="season", name="stream_url", field=models.URLField(blank=True, max_length=300)),
        migrations.RunPython(set_stream, migrations.RunPython.noop),
    ]
