"""Seed the catalog with sample categories and items for local testing."""

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from catalog.models import Category, Item

CATALOG = {
    "Electronics": (
        "Gadgets, devices and accessories",
        [
            ("Wireless Mouse", "Ergonomic 2.4GHz mouse with USB receiver", "24.99"),
            ("Mechanical Keyboard", "87-key, brown switches, RGB backlight", "89.00"),
            ("USB-C Hub", "7-in-1 hub with HDMI, SD and 100W PD", "39.50"),
            ("Noise-Cancelling Headphones", "Over-ear, 30h battery", "199.99"),
            ("27-inch Monitor", "1440p IPS, 144Hz", "279.00"),
        ],
    ),
    "Books": (
        "Printed and digital books",
        [
            ("Two Scoops of Django", "Best practices for Django", "45.00"),
            ("Fluent Python", "Clear, concise, effective programming", "59.99"),
            ("Designing Data-Intensive Applications", "Big ideas behind reliable systems", "49.95"),
            ("The Pragmatic Programmer", "20th anniversary edition", "42.00"),
        ],
    ),
    "Home & Kitchen": (
        "Everyday household essentials",
        [
            ("Coffee Grinder", "Burr grinder, 15 grind settings", "64.99"),
            ("Chef's Knife", "8-inch stainless steel", "34.00"),
            ("French Press", "1L borosilicate glass", "22.50"),
            ("Cast Iron Skillet", "12-inch, pre-seasoned", "29.99"),
        ],
    ),
    "Sports": (
        "Fitness and outdoor gear",
        [
            ("Yoga Mat", "6mm non-slip", "19.99"),
            ("Adjustable Dumbbells", "Pair, 2.5-24kg", "249.00"),
            ("Running Shoes", "Lightweight road runners", "119.00"),
        ],
    ),
}

UNCATEGORISED = [
    ("Gift Card", "Store credit, any amount", "25.00"),
    ("Mystery Box", "A surprise selection", "9.99"),
]


def _seed_item(name: str, description: str, price: str, category: Category | None) -> bool:
    """Create the item unless one with this name already exists in this category.

    Returns True when the item was created. ``category=None`` matches uncategorised items.
    """
    if Item.objects.filter(name=name, category=category).exists():
        return False
    Item.objects.create(name=name, description=description, price=Decimal(price), category=category)
    return True


class Command(BaseCommand):
    """Management command: seed_catalog."""

    help = (
        "Create sample categories and items (idempotent; matches categories on name "
        "and items on name and category)."
    )

    @transaction.atomic
    def handle(self, *args: object, **options: object) -> None:
        """Seed the sample catalogue in one transaction.

        Idempotent: existing categories and items are left unchanged; prints how many
        items were created.
        """
        created = 0
        for cat_name, (cat_desc, items) in CATALOG.items():
            category, _ = Category.objects.get_or_create(
                name=cat_name, defaults={"description": cat_desc}
            )
            for name, desc, price in items:
                created += _seed_item(name, desc, price, category)
        for name, desc, price in UNCATEGORISED:
            created += _seed_item(name, desc, price, None)

        self.stdout.write(
            self.style.SUCCESS(
                f"Created {created} items. Totals: {Category.objects.count()} categories, "
                f"{Item.objects.count()} items."
            )
        )
