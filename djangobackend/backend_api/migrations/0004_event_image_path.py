from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("backend_api", "0003_chatmessage"),
    ]

    operations = [
        migrations.AddField(
            model_name="event",
            name="image_path",
            field=models.CharField(blank=True, max_length=512, null=True),
        ),
    ]
