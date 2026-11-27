from django.db import migrations


def set_logo(apps, schema_editor):
    apps.get_model("league", "LeagueTeam").objects.filter(name="Flow Genius", logo="").update(logo="league/logos/flowgenius.png")


class Migration(migrations.Migration):
    dependencies = [("league", "0010_leagueteam_withdrawn")]
    operations = [migrations.RunPython(set_logo, migrations.RunPython.noop)]
