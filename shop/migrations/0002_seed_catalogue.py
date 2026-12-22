from django.db import migrations

CATALOGUE = [
    {"sku": "lamp", "name": "Maple lamp", "unit_price_cents": 8000, "stock": 5},
    {"sku": "bulb", "name": "Spare bulb", "unit_price_cents": 1200, "stock": 5},
]


def seed(apps, schema_editor):
    Product = apps.get_model("shop", "Product")
    Product.objects.bulk_create(Product(**row) for row in CATALOGUE)


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
