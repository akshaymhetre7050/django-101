"""Tests for the seed_catalog management command (idempotency, categories, duplicates)."""

import io
from decimal import Decimal

from django.core.management import call_command

from catalog.management.commands.seed_catalog import CATALOG, UNCATEGORISED
from catalog.models import Category, Item

SEEDED_ITEMS = sum(len(items) for _, items in CATALOG.values()) + len(UNCATEGORISED)


def _seed() -> str:
    """Run the command and return what it printed."""
    out = io.StringIO()
    call_command("seed_catalog", stdout=out)
    return out.getvalue()


def test_first_run_creates_every_category_and_item():
    """A fresh database receives all categories and items from the seed constants."""
    output = _seed()

    assert Category.objects.count() == len(CATALOG)
    assert Item.objects.count() == SEEDED_ITEMS
    assert f"Created {SEEDED_ITEMS} items" in output


def test_second_run_creates_nothing():
    """Running the command twice leaves the counts unchanged."""
    _seed()
    output = _seed()

    assert Category.objects.count() == len(CATALOG)
    assert Item.objects.count() == SEEDED_ITEMS
    assert "Created 0 items" in output


def test_uncategorised_items_have_no_category():
    """Gift Card and Mystery Box are seeded without a category."""
    _seed()

    for name, _, _ in UNCATEGORISED:
        assert Item.objects.get(name=name).category is None


def test_existing_duplicate_item_name_does_not_crash_or_add_more():
    """Pre-existing duplicate uncategorised names are tolerated and left alone."""
    for _ in range(2):
        Item.objects.create(name="Gift Card", price=Decimal("1.00"))

    _seed()

    assert Item.objects.filter(name="Gift Card").count() == 2


def test_same_name_in_another_category_does_not_block_seeding():
    """Items match on name and category, so another category's item does not block it."""
    other = Category.objects.create(name="Other")
    Item.objects.create(name="Yoga Mat", price=Decimal("5.00"), category=other)

    _seed()

    assert Item.objects.filter(name="Yoga Mat").count() == 2
    assert Item.objects.filter(name="Yoga Mat", category__name="Sports").exists()
