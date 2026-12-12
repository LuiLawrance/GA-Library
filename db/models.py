"""SQLAlchemy models mirroring the full DATA_GA/DATA_GENERAL JSON data model.

The migration proceeded domain by domain (see the migration plan) — `users`
first, then the card catalog and pricing reads. Admin settings deliberately
stayed out: SETTINGS.json is their sole source of truth in every mode (see
settings.py), and the `app_settings` table that briefly mirrored them was
dropped in migration a1b2c3d4e5f6. Models whose app.py routes aren't wired
to Postgres yet still exist here so the schema and the import script
(scripts/migrate_json_to_pg.py) stay complete.

Primary keys reuse the JSON data's own string IDs (card_id, edition_id,
foil_id, slug, ...) wherever one already exists, so a table reads 1:1
against the JSON file it replaces. Surrogate integer keys are used where the
JSON has none (rules, errors, price rows, bins, sections, decks, deck cards,
watchlist/wishlist entries) — and, since migration 9b8c7d6e5f4a, for `users`
too: username is mutable (renames, omnidex_id changes) so it can't safely be
a key other tables embed in a foreign key, the same reasoning that keeps
edition_id/foil_id off of price_listings/price_sales as anything but plain
columns.

Note: `datetime` is imported as a module (`import datetime as dt`, referenced
as `dt.date`/`dt.datetime`) rather than `from datetime import date, datetime`
— several columns below are themselves named `date`/`created_at` etc., and a
bare `date`/`datetime` type import gets shadowed by SQLAlchemy's annotation
resolution once a same-named column exists on the class, silently producing
the wrong `nullable` value instead of an error (confirmed while writing
CardRule.date below — it came out NOT NULL despite `| None` until this
import was qualified).
"""

import datetime as dt

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, LargeBinary, Numeric, Text,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# ── Users & settings ─────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    # Surrogate key, same pattern as price_listings/price_sales/decks/etc.
    # username used to be the primary key directly; every dependent table
    # below now points at this id instead, so a username can be changed
    # (rename, or omnidex_id) without having to cascade that value through
    # every FK that used to embed it.
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    auth_type: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Free-text notes admins keep on a user (Admin -> Users panel). Distinct
    # from `notes` above (an unused JSONB list from the initial schema).
    admin_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # User-supplied Omnidex ID. NULL until the user sets it; unique across all
    # users; immutable once set (enforced in app.py, not the schema).
    omnidex_id: Mapped[str | None] = mapped_column(Text, unique=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=dt.datetime.utcnow)
    # Hides the public /#<omnidex_id> profile from everyone but the owner —
    # see user.user_set_profile_private.
    profile_private: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false"),
    )


# ── Card catalog ──────────────────────────────────────────────────────────────

class FeaturedSetGroup(Base):
    __tablename__ = "featured_set_groups"

    group_name: Mapped[str] = mapped_column(Text, primary_key=True)
    image_path: Mapped[str | None] = mapped_column(Text)
    # Position in the Featured Sets API's own list (newest release first).
    # Without it, GET /api/sets/featured read groups back in Postgres's
    # physical row order, which drifts on every upsert.
    position: Mapped[int | None]


class Set(Base):
    __tablename__ = "sets"

    slug: Mapped[str] = mapped_column(Text, primary_key=True)
    prefix: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    featured_group: Mapped[str | None] = mapped_column(ForeignKey("featured_set_groups.group_name"))
    # Position within featured_group's own list — FEATURED_SETS.json orders
    # each group's member sets deliberately (e.g. "PRD, PRD 1st, PRDG, ..."),
    # an ordering with no other natural sort key, so it's preserved
    # explicitly rather than left to fall out of insertion/alphabetical order.
    featured_position: Mapped[int | None]
    image_path: Mapped[str | None] = mapped_column(Text)
    last_searched: Mapped[dt.date | None] = mapped_column(Date)
    tcgplayer_group_id: Mapped[str | None] = mapped_column(Text)


class Card(Base):
    __tablename__ = "cards"

    card_id: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str | None] = mapped_column(Text)
    element: Mapped[str | None] = mapped_column(Text)
    effect: Mapped[str | None] = mapped_column(Text)
    effect_html: Mapped[str | None] = mapped_column(Text)
    effect_raw: Mapped[str | None] = mapped_column(Text)
    legality_draft: Mapped[bool | None] = mapped_column(Boolean)
    legality_pantheon: Mapped[bool | None] = mapped_column(Boolean)
    legality_standard: Mapped[bool | None] = mapped_column(Boolean)
    cost_memory: Mapped[int | None]
    cost_reserve: Mapped[int | None]
    durability: Mapped[int | None]
    level: Mapped[int | None]
    life: Mapped[int | None]
    power: Mapped[int | None]
    # Most cards carry a numeric Speed stat, but some (confirmed in real
    # source data — see scripts/migrate_json_to_pg.py's _split_speed) encode
    # a boolean "Fast" keyword under the same INFO.json "speed" key instead
    # of a number. Kept as two columns rather than overloading one, so the
    # numeric case stays a real INTEGER instead of degrading to text for
    # everyone to accommodate the rarer boolean case.
    speed: Mapped[int | None]
    speed_fast: Mapped[bool | None] = mapped_column(Boolean)
    types: Mapped[list | None] = mapped_column(JSONB)
    last_synced: Mapped[dt.date | None] = mapped_column(Date)
    # Admin-created card the Grand Archive API doesn't have (custom_cards.py)
    # — API syncs skip it. Never in catalog upserts' update columns, so a
    # re-save can't flip it back (see catalog_sync.CARD_UPDATE_COLS).
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class CardSlug(Base):
    __tablename__ = "card_slugs"

    slug: Mapped[str] = mapped_column(Text, primary_key=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.card_id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)


class CardRule(Base):
    __tablename__ = "card_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.card_id"), nullable=False, index=True)
    date: Mapped[dt.date | None] = mapped_column(Date)
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, nullable=False)


class Edition(Base):
    __tablename__ = "editions"

    edition_id: Mapped[str] = mapped_column(Text, primary_key=True)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.card_id"), nullable=False, index=True)
    set_slug: Mapped[str | None] = mapped_column(ForeignKey("sets.slug"), index=True)
    collector_number: Mapped[str | None] = mapped_column(Text)
    rarity: Mapped[int | None]
    illustrator: Mapped[str | None] = mapped_column(Text)
    flavor: Mapped[str | None] = mapped_column(Text)
    date_created: Mapped[dt.date | None] = mapped_column(Date)
    date_release: Mapped[dt.date | None] = mapped_column(Date)
    date_update: Mapped[dt.date | None] = mapped_column(Date)
    # ID_TCGPLAYER.json's top-level (main-product) entry folded onto the edition.
    # The last_sales / last_listings clocks that used to live here (and on
    # foil_tcg_overrides) moved to marketplace_scrape_clocks — they're now
    # per-marketplace, not TCGPlayer-only.
    tcg_product_id: Mapped[str | None] = mapped_column(Text)
    tcg_is_no_listings: Mapped[bool] = mapped_column(Boolean, default=False)
    # True when this edition's TCGPlayer product page labels its rows'
    # conditions the opposite of what its actual foil data expects — e.g. a
    # foil-only print TCGPlayer nonetheless sells as a single unlabeled ("Near
    # Mint", no " Foil" suffix) product. Admin-set per edition (see
    # api_tcgplayer.get_foil_kind_swapped) — there's no way to autodetect it,
    # since TCGPlayer gives no separate signal beyond the label itself.
    # Flips FOIL<->NONFOIL classification when storing scraped rows (see
    # pricing_ga._store_sales_tcg / _store_listings_tcg) rather than affecting
    # the scrape itself.
    tcg_foil_kind_swapped: Mapped[bool] = mapped_column(Boolean, default=False)
    # Admin-created printing the API doesn't have (custom_cards.py) — on a
    # custom card, or a missing printing (e.g. a new promo) on a real one. Its
    # art is in custom_images. Not in EDITION_CATALOG_COLS, so API syncs of
    # the card leave it set.
    is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class CustomImage(Base):
    """Uploaded art for a custom edition. Bytes live here (not just on disk) so
    every instance sharing this database — local and Railway each have their
    own DATA_GA disk — can serve it; each caches it to its own
    DATA_GA/IMAGES_GA/{edition_id}.jpg on first view (custom_cards.py)."""
    __tablename__ = "custom_images"

    edition_id: Mapped[str] = mapped_column(
        ForeignKey("editions.edition_id", ondelete="CASCADE"), primary_key=True)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Foil(Base):
    """Unifies INFO.json's top-level foils and their nested `variants` (e.g.
    Curio Foils) into one table/ID space — parent_foil_id is NULL for a
    top-level foil, set for a variant nested under that foil.

    Primary key is (edition_id, foil_id), NOT foil_id alone: confirmed
    against the real local data that foil_id/variant_id strings are only
    unique WITHIN their own edition's `foils` dict, not globally — the same
    id (e.g. the "temp" TEMP_FOIL_ID sentinel, but also plenty of ordinary
    ids) repeats across many unrelated editions. card_id and edition_id ARE
    confirmed globally unique, so those stay single-column keys."""
    __tablename__ = "foils"
    __table_args__ = (
        ForeignKeyConstraint(["edition_id", "parent_foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    edition_id: Mapped[str] = mapped_column(ForeignKey("editions.edition_id"), primary_key=True)
    foil_id: Mapped[str] = mapped_column(Text, primary_key=True)
    parent_foil_id: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str | None] = mapped_column(Text)
    population: Mapped[int | None]
    printing: Mapped[bool | None] = mapped_column(Boolean)


class FoilTcgOverride(Base):
    """Sparse — only for variants (Curio Foils etc.) sold as their own
    separate TCGPlayer product, distinct from their parent foil's.

    The last_sales / last_listings clocks moved to marketplace_scrape_clocks
    (keyed with the same foil_id) — they're per-marketplace now."""
    __tablename__ = "foil_tcg_overrides"
    __table_args__ = (
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    edition_id: Mapped[str] = mapped_column(Text, primary_key=True)
    foil_id: Mapped[str] = mapped_column(Text, primary_key=True)
    product_id: Mapped[str | None] = mapped_column(Text)
    is_no_listings: Mapped[bool] = mapped_column(Boolean, default=False)


class MarketplaceScrapeClock(Base):
    """"Last Sales" / "Last Listings" date per marketplace, per edition and per
    Curio-Foil override — shown in the admin Pricing detail (with the ❌ clear
    buttons) and as the list's Sales/Listings day-count badges.

    Sparse, same "row exists only when set" style as FoilTcgOverride. foil_id is
    "" (not NULL — keeps the composite PK and ON CONFLICT upserts clean) for the
    edition-level / main-product clock, or a variant foil_id for a Curio Foil's
    own separate clock. marketplace is one of api_tcgplayer.MARKETPLACES; the
    TCGPlayer scraper and its once-a-day listings gate only ever touch the
    "TCGPlayer" rows (via the back-compat wrappers in api_tcgplayer.py)."""
    __tablename__ = "marketplace_scrape_clocks"
    __table_args__ = (
        CheckConstraint("field IN ('sales', 'listings')", name="marketplace_scrape_clocks_field_check"),
    )

    edition_id: Mapped[str] = mapped_column(
        ForeignKey("editions.edition_id", ondelete="CASCADE"), primary_key=True)
    foil_id: Mapped[str] = mapped_column(Text, primary_key=True, default="")
    marketplace: Mapped[str] = mapped_column(Text, primary_key=True)
    field: Mapped[str] = mapped_column(Text, primary_key=True)  # "sales" | "listings"
    last_date: Mapped[dt.date] = mapped_column(Date, nullable=False)


class PricingFlag(Base):
    """The admin "Needs Action" log — one row per product page a scrape flagged
    for a manual look (see needs_action.py). Today the only reason is
    "sales_window": the logged-out TCGPlayer sales popup only ever shows the
    five most recent sales, so a scrape that stores 3+ new ones may have missed
    older sales that scrolled out of that window.

    At most one OPEN row per (edition_id, foil_id, marketplace, reason) — a
    re-flag while still open adds onto it (new_sales / scrape_count /
    last_flagged_at) instead of stacking duplicates. Resolved rows are kept as
    the log's history. foil_id is "" for the edition's main product, or a Curio
    Foil's id for its own separate product page — same convention as
    marketplace_scrape_clocks."""
    __tablename__ = "pricing_flags"
    __table_args__ = (
        Index("ix_pricing_flags_open", "edition_id", "foil_id", "marketplace", "reason",
              unique=True, postgresql_where=text("resolved_at IS NULL")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[str] = mapped_column(
        ForeignKey("editions.edition_id", ondelete="CASCADE"), nullable=False, index=True)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False, default="")
    marketplace: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    new_sales: Mapped[int] = mapped_column(nullable=False, default=0)
    scrape_count: Mapped[int] = mapped_column(nullable=False, default=1)
    # One entry per flagged scrape: {"previous_latest": iso | None,
    # "earliest_new": iso, "new_sales": int, "flagged_at": iso} — the window
    # missed sales would fall in (see needs_action.flag_sales_window).
    gaps: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    first_flagged_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_flagged_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(Text)


class IssueReport(Base):
    """A user-submitted "Report an issue" ticket (topbar ❓ button) — see
    reports.py. reporter is the signed-in username at submit time, or NULL for
    a guest; kept as plain text (like resolved_by) rather than a users FK so a
    report outlives a renamed or deleted account. Resolved rows are kept as
    history."""
    __tablename__ = "issue_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    page_url: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    reporter: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(Text)
    admin_note: Mapped[str | None] = mapped_column(Text)


class ThemaScore(Base):
    __tablename__ = "thema_scores"
    __table_args__ = (CheckConstraint("foil_type IN ('nonfoil', 'foil')", name="thema_scores_foil_type_check"),)

    edition_id: Mapped[str] = mapped_column(ForeignKey("editions.edition_id"), primary_key=True)
    foil_type: Mapped[str] = mapped_column(Text, primary_key=True)
    charm: Mapped[int | None]
    ferocity: Mapped[int | None]
    grace: Mapped[int | None]
    mystique: Mapped[int | None]
    valor: Mapped[int | None]
    dynamic: Mapped[bool | None] = mapped_column(Boolean)


class CardError(Base):
    """Flat append-only log — identifier is free-text in the source data
    (an edition_id, a URL, a card name, ...) so it isn't a real FK."""
    __tablename__ = "card_errors"

    id: Mapped[int] = mapped_column(primary_key=True)
    occurred_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    identifier: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


# ── Pricing ───────────────────────────────────────────────────────────────────

class PriceListing(Base):
    __tablename__ = "price_listings"
    __table_args__ = (
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
        Index("ix_price_listings_edition_id_foil_id", "edition_id", "foil_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[str] = mapped_column(Text, nullable=False)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    marketplace: Mapped[str | None] = mapped_column(Text)
    price: Mapped[float | None] = mapped_column(Numeric(10, 2))
    quantity: Mapped[int | None]
    condition: Mapped[str | None] = mapped_column(Text)


class PriceSale(Base):
    """No uniqueness on the row's values: two separate sales of the same
    printing on the same day at the same price/condition are both real (the
    unique constraint that used to collapse them was dropped in migration
    c9d0e1f2a3b4). Duplicate protection lives in the writers — see
    pricing_ga's settled-date scrape rule and count-aware import dedup."""
    __tablename__ = "price_sales"
    __table_args__ = (
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
        Index("ix_price_sales_edition_id_foil_id", "edition_id", "foil_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    edition_id: Mapped[str] = mapped_column(Text, nullable=False)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    marketplace: Mapped[str | None] = mapped_column(Text)
    price: Mapped[float | None] = mapped_column(Numeric(10, 2))
    quantity: Mapped[int | None]
    condition: Mapped[str | None] = mapped_column(Text)


# ── Inventory (schema only this stage — see plan) ──────────────────────────────

class InventoryBin(Base):
    __tablename__ = "inventory_bins"
    __table_args__ = (UniqueConstraint("user_id", "name"), UniqueConstraint("user_id", "pub_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Stable, opaque per-bin handle minted once at creation and never rewritten
    # on rename — the second segment of a public bin URL
    # (/collection?omni=<omnidex_id>&bin=<pub_id>). Same rationale as Deck.pub_id.
    pub_id: Mapped[str] = mapped_column(Text, nullable=False)
    desc: Mapped[str | None] = mapped_column(Text)
    banner: Mapped[str | None] = mapped_column(Text)
    symbol: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list | None] = mapped_column(JSONB)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)


class InventorySection(Base):
    __tablename__ = "inventory_sections"
    __table_args__ = (UniqueConstraint("bin_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    bin_id: Mapped[int] = mapped_column(ForeignKey("inventory_bins.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int | None]


class InventoryCard(Base):
    __tablename__ = "inventory_cards"
    __table_args__ = (
        UniqueConstraint("section_id", "card_id", "edition_id", "foil_id"),
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("inventory_sections.id", ondelete="CASCADE"), nullable=False)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.card_id"), nullable=False)
    edition_id: Mapped[str] = mapped_column(Text, nullable=False)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(nullable=False)


# ── Decks (schema only this stage — see plan) ───────────────────────────────────

class Deck(Base):
    __tablename__ = "decks"
    __table_args__ = (UniqueConstraint("user_id", "name"), UniqueConstraint("user_id", "pub_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Stable, opaque per-deck handle minted once at creation and never
    # rewritten on rename — the second segment of a public deck URL
    # (/decks?omni=<omnidex_id>&deck=<pub_id>), so shared links survive the
    # owner renaming the deck. Same rationale as users.omnidex_id.
    pub_id: Mapped[str] = mapped_column(Text, nullable=False)
    desc: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str | None] = mapped_column(Text)
    banner: Mapped[str | None] = mapped_column(Text)
    symbol: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list | None] = mapped_column(JSONB)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    edition_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[dt.date | None] = mapped_column(Date)
    modified_at: Mapped[dt.date | None] = mapped_column(Date)


class DeckSection(Base):
    __tablename__ = "deck_sections"
    __table_args__ = (UniqueConstraint("deck_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int | None]


class DeckCard(Base):
    __tablename__ = "deck_cards"
    __table_args__ = (
        UniqueConstraint("section_id", "card_id", "edition_id", "foil_id"),
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("deck_sections.id", ondelete="CASCADE"), nullable=False)
    card_id: Mapped[str] = mapped_column(ForeignKey("cards.card_id"), nullable=False)
    edition_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    foil_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[int] = mapped_column(nullable=False)
    position: Mapped[int | None]


# ── Collaborative access (Postgres-only feature) ──────────────────────────────
# A row grants one user (grantee) a role on one bin/deck they don't own. The
# owner is never a row here — it's inventory_bins.user_id / decks.user_id.
# Roles, low → high: viewer (see it even when private), editor (cards, sections,
# details, bulk import), manager (+ toggle public, manage collaborators).
# Only the owner can delete the bin/deck. See _bin_access / _deck_access in app.py.
_SHARE_ROLES = ("viewer", "editor", "manager")


class BinShare(Base):
    __tablename__ = "bin_shares"
    __table_args__ = (
        UniqueConstraint("bin_id", "grantee_id"),
        CheckConstraint("role IN ('viewer', 'editor', 'manager')", name="ck_bin_shares_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    bin_id: Mapped[int] = mapped_column(ForeignKey("inventory_bins.id", ondelete="CASCADE"), nullable=False)
    grantee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=dt.datetime.utcnow)


class DeckShare(Base):
    __tablename__ = "deck_shares"
    __table_args__ = (
        UniqueConstraint("deck_id", "grantee_id"),
        CheckConstraint("role IN ('viewer', 'editor', 'manager')", name="ck_deck_shares_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("decks.id", ondelete="CASCADE"), nullable=False)
    grantee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=dt.datetime.utcnow)


# ── Watchlist / Wishlist (schema only this stage — see plan) ───────────────────

class WatchlistEntry(Base):
    __tablename__ = "watchlist_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "edition_id", "foil_id"),
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    edition_id: Mapped[str] = mapped_column(Text, nullable=False)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False)
    added_date: Mapped[dt.date | None] = mapped_column(Date)


class WishlistEntry(Base):
    """Placeholder — wishlist has no implemented behavior anywhere in the app
    yet (see plan); mirrors watchlist's shape as a starting point."""
    __tablename__ = "wishlist_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "edition_id", "foil_id"),
        ForeignKeyConstraint(["edition_id", "foil_id"], ["foils.edition_id", "foils.foil_id"]),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    edition_id: Mapped[str] = mapped_column(Text, nullable=False)
    foil_id: Mapped[str] = mapped_column(Text, nullable=False)
    added_date: Mapped[dt.date | None] = mapped_column(Date)


# ── Omnidex events ────────────────────────────────────────────────────────────
#
# Organized-play events pulled from the Grand Archive API's /omnidex/events/*
# endpoints (see events_ga.py). Same split as the card catalog: one shared
# normalized record (events_ga._build_event_record) feeds both the JSON files
# (DATA_GA/EVENTS_GA/*) and these tables (db/event_sync.py). The API has no
# "list events" endpoint, so an event only lands here once someone adds it by
# ID; a refresh replaces all of its child rows in one transaction.

class Event(Base):
    __tablename__ = "events"

    # The Omnidex's own numeric event id (omni.gatcg.com/events/{event_id}).
    event_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    setting: Mapped[str | None] = mapped_column(Text)
    structure: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(Text)
    ranked: Mapped[bool | None] = mapped_column(Boolean)
    description: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    vp_multiplier: Mapped[float | None] = mapped_column(Numeric)
    swiss_rounds: Mapped[int | None]
    swiss_match_config: Mapped[str | None] = mapped_column(Text)
    se_cut_size: Mapped[int | None]
    se_match_config: Mapped[str | None] = mapped_column(Text)
    team_size: Mapped[int | None]
    has_decklists: Mapped[bool | None] = mapped_column(Boolean)
    host_id: Mapped[int | None]
    host_name: Mapped[str | None] = mapped_column(Text)
    host_address: Mapped[str | None] = mapped_column(Text)
    host_country: Mapped[str | None] = mapped_column(Text)
    season_id: Mapped[int | None]
    season_name: Mapped[str | None] = mapped_column(Text)
    player_count: Mapped[int] = mapped_column(nullable=False, default=0)
    team_count: Mapped[int] = mapped_column(nullable=False, default=0)
    # [{id, status, type}, ...] — tiny, read whole, never queried into.
    stages: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # The /statistics payload (element/champion breakdowns, once revealed).
    statistics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    last_synced: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class OmnidexPlayer(Base):
    """Shared player directory across every stored event — the latest
    snapshot seen of each Omnidex account (cp/rank/emblem move over time, so
    whichever event synced most recently wins). Event rows reference a player
    by id only, the way editions reference cards."""
    __tablename__ = "omnidex_players"

    player_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    username: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    cp: Mapped[int | None]
    emblem: Mapped[str | None] = mapped_column(Text)
    rank: Mapped[int | None]
    judge_level: Mapped[int | None]
    judge_experience: Mapped[int | None]
    updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class EventEntrant(Base):
    """One player's or judge's participation in one event."""
    __tablename__ = "event_entrants"
    __table_args__ = (
        CheckConstraint("role IN ('player', 'judge')", name="ck_event_entrants_role"),
    )

    event_id: Mapped[int] = mapped_column(ForeignKey("events.event_id", ondelete="CASCADE"), primary_key=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("omnidex_players.player_id"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(Text, primary_key=True)
    final_placement: Mapped[int | None]
    team_name: Mapped[str | None] = mapped_column(Text)
    team_slot: Mapped[int | None]


class EventStanding(Base):
    """One row of the Swiss standings, in the API's own order (`position`).
    Exactly one of player_id (1v1 formats) / team_name (team formats) is set."""
    __tablename__ = "event_standings"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.event_id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    player_id: Mapped[int | None]
    team_name: Mapped[str | None] = mapped_column(Text)
    final_placement: Mapped[int | None]
    status: Mapped[str | None] = mapped_column(Text)
    # statsWins / statsLosses / statsPercentOMW / tiebreaker / ... exactly as
    # the API names them — ~15 numbers only ever displayed together.
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class EventMatch(Base):
    """One match of one round of one stage. `pairing` holds both sides
    ([{id, score, status, dropped, eloChange?}, ...]) — `id` is a player id in
    1v1 formats and a team name in team formats."""
    __tablename__ = "event_matches"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.event_id", ondelete="CASCADE"), primary_key=True)
    stage_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    round_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    match_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    stage_type: Mapped[str | None] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    pairing: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class EventDecklist(Base):
    """A player's public decklist. Sections are [{card, quantity}, ...] keyed
    by card *name* (that's all the API gives) — the UI links each one to a
    card search rather than joining to cards.card_id."""
    __tablename__ = "event_decklists"

    event_id: Mapped[int] = mapped_column(ForeignKey("events.event_id", ondelete="CASCADE"), primary_key=True)
    player_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    visible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    main: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    material: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    sideboard: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


# ── Timeline ──────────────────────────────────────────────────────────────────

class TimelineEvent(Base):
    """An admin-curated dated milestone — a set release, a World/Ascent
    tournament, a banlist update — recorded from Admin → Cards → Events (see
    timeline.py) so other features can line data up against it later.

    Kept apart from `events` on purpose: those rows are Omnidex API snapshots
    that a refresh rewrites and an admin can delete, while these are
    hand-entered and outlive both. omnidex_event_id ties a tournament entry to
    its Omnidex event when the API has one; it's a plain column, not a
    foreign key, so the link survives that event being deleted locally (and
    re-fetched later) and doesn't require the event to be stored to save.
    set_prefixes is likewise plain data (the user-facing set codes, as a JSON
    list — a release can cover several sets). Which fields a category uses
    is timeline.CATEGORY_FIELDS."""
    __tablename__ = "timeline_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    set_prefixes: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"),
    )
    omnidex_event_id: Mapped[int | None] = mapped_column(index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(Text)
