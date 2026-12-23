from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("ui", "0046_edxvideoimageupload"),
    ]

    operations = [
        migrations.AddField(
            model_name="videothumbnail",
            name="uploaded_by_user",
            field=models.BooleanField(default=False),
        ),
    ]
