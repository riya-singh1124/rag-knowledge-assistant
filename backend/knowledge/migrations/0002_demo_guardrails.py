from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("knowledge", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="document",
            name="pinned",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="DailySpend",
            fields=[
                ("day", models.DateField(primary_key=True, serialize=False)),
                ("usd", models.DecimalField(decimal_places=8, default=0, max_digits=12)),
            ],
        ),
    ]
