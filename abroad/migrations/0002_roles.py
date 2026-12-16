from django.db import migrations

ROLES = ["Student", "Advisor", "EA Admin", "Risk Officer"]


def create_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    for name in ROLES:
        Group.objects.get_or_create(name=name)


class Migration(migrations.Migration):
    dependencies = [
        ("abroad", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]
    # Reversing keeps the groups: they may already have members.
    operations = [migrations.RunPython(create_roles, migrations.RunPython.noop)]
