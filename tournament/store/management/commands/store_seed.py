# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from django.core.management.base import BaseCommand

from store.models import Product
from store.seed_data import SEED_PRODUCTS


def seed(update_prices=False):
    created = updated = 0
    for row in SEED_PRODUCTS:
        row = dict(row)
        code = row.pop("code")
        obj = Product.objects.filter(code=code).first()
        if obj is None:
            Product.objects.create(code=code, **row)
            created += 1
            continue
        changed = False
        for k, v in row.items():
            if k == "price_kzt":
                if update_prices and obj.price_kzt != v:
                    obj.price_kzt = v
                    changed = True
            elif not getattr(obj, k) and getattr(obj, k) != v:  # only fill blanks, keep staff edits
                setattr(obj, k, v)
                changed = True
        if changed:
            obj.save()
            updated += 1
    return created, updated


class Command(BaseCommand):
    help = "Идемпотентно создаёт/дополняет стартовый каталог магазина."

    def add_arguments(self, parser):
        parser.add_argument("--update-prices", action="store_true", help="Перезаписать цены значениями из seed.")

    def handle(self, *args, **opts):
        c, u = seed(opts["update_prices"])
        self.stdout.write(f"created={c} updated={u}")
