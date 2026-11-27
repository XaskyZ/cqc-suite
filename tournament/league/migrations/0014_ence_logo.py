from django.db import migrations


def set_logo(apps, schema_editor):
    apps.get_model("league", "LeagueTeam").objects.filter(name="ENCE", logo="").update(logo="league/logos/ence.png")


class Migration(migrations.Migration):
    dependencies = [("league", "0013_board_site_nick")]
    operations = [migrations.RunPython(set_logo, migrations.RunPython.noop)]
