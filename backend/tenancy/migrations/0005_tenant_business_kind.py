from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('tenancy', '0004_location_clock_radius_m_location_latitude_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='tenant',
            name='business_kind',
            field=models.CharField(blank=True, db_default='', default='', help_text='What the owner runs, in their words, when it is not one of the templates (e.g. Cinema)', max_length=60),
        ),
    ]
