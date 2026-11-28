# (slug, title, superuser_only). Order = order in the tab bar.
TABS = [
    ("overview", "Обзор", False),
    ("tournament", "Турнир", False),
    ("teams", "Команды", False),
    ("players", "Игроки", False),
    ("payments", "Платежи", False),
    ("matches", "Матчи", False),
    ("league", "Лига", False),
    ("announcements", "Объявления", False),
    ("users", "Пользователи", False),
    ("journal", "Журнал", False),
    ("system", "Система", False),
]
SLUGS = [slug for slug, _, _ in TABS]
