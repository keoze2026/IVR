from django.db import migrations, models


class Migration(migrations.Migration):
    """Erased contacts have no number left, so they must not count as duplicates."""

    dependencies = [("contacts", "0002_toll_free_timezone")]

    operations = [
        migrations.RemoveConstraint(model_name="contact", name="uniq_contact_per_list"),
        migrations.AddConstraint(
            model_name="contact",
            constraint=models.UniqueConstraint(
                condition=models.Q(("phone_e164", ""), _negated=True),
                fields=("contact_list", "phone_e164"),
                name="uniq_contact_per_list",
            ),
        ),
    ]
