from django.db import migrations


def set_logo(apps, schema_editor):
    apps.get_model("league", "LeagueTeam").objects.filter(name="PARAGON", logo="").update(logo="league/logos/paragon.png")


class Migration(migrations.Migration):
    dependencies = [("league", "0006_season_lifecycle")]
    operations = [migrations.RunPython(set_logo, migrations.RunPython.noop)]
