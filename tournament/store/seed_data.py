# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Starter catalog (from cqcstore/lib/shop.mjs). supplier_label values are GUESSES - verify against Smile One."""
D, B, P = "diamonds", "bonus", "passes"


def _p(code, kind, base, bonus, price, mx, sort, label, **kw):
    return dict(code=code, kind=kind, base=base, bonus=bonus, price_kzt=price, max_qty=mx, sort=sort,
                supplier_label=label, **kw)


SEED_PRODUCTS = [
    _p("weekly", P, 220, 0, 728, 1, 10, "Weekly Diamond Pass", title_ru="Алмазный пропуск", title_kz="Алмас абонементі",
       tag="7 дней", detail="Награды выдаются в течение 7 дней. Состав и лимиты перед запуском сверяются со Smile One."),
    _p("twilight", P, 0, 0, 3853, 1, 20, "Twilight Pass", title_ru="Сумеречный пропуск", title_kz="Ымырт абонементі",
       tag="Пропуск", detail="Условия получения наград и доступность проверяются перед запуском продаж."),
    _p("d55", D, 50, 5, 374, 5, 30, "55 Diamonds"),
    _p("d86", D, 78, 8, 589, 5, 40, "86 Diamonds"),
    _p("d172", D, 156, 16, 1168, 5, 50, "172 Diamonds"),
    _p("d257", D, 234, 23, 1699, 5, 60, "257 Diamonds"),
    _p("d344", D, 312, 32, 2288, 5, 70, "344 Diamonds"),
    _p("d706", D, 625, 81, 4594, 5, 80, "706 Diamonds"),
    _p("d2195", D, 1860, 335, 13907, 5, 90, "2195 Diamonds"),
    _p("b100", B, 50, 50, 374, 1, 100, "50+50 Diamonds"),
    _p("b300", B, 150, 150, 1120, 1, 110, "150+150 Diamonds"),
    _p("b500", B, 250, 250, 1795, 1, 120, "250+250 Diamonds"),
    _p("b1000", B, 500, 500, 3685, 1, 130, "500+500 Diamonds"),
]
