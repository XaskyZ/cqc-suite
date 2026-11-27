"""Supplier side is accounted in Smile Coins (Brazilian Smile One account), not tenge.

Renames keep the data; the columns become decimals because coin amounts can be fractional.
"""
import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('store', '0003_smileone_supplier'),
    ]

    operations = [
        migrations.RenameField(model_name='product', old_name='cost_kzt', new_name='cost_coins'),
        migrations.RenameField(model_name='order', old_name='supplier_cost_kzt', new_name='supplier_cost_coins'),
        migrations.RenameField(model_name='supplierledger', old_name='amount_kzt', new_name='amount_coins'),
        migrations.AlterField(
            model_name='product',
            name='cost_coins',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True,
                                      validators=[django.core.validators.MinValueValidator(0)],
                                      verbose_name='Закупка, Smile Coins'),
        ),
        migrations.AlterField(
            model_name='order',
            name='supplier_cost_coins',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True,
                                      validators=[django.core.validators.MinValueValidator(0)]),
        ),
        migrations.AlterField(
            model_name='supplierledger',
            name='amount_coins',
            field=models.DecimalField(decimal_places=2, max_digits=12),
        ),
        migrations.AddField(
            model_name='storesettings',
            name='coin_rate_kzt',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=10, null=True,
                                      verbose_name='Курс: ₸ за 1 Smile Coin'),
        ),
    ]
