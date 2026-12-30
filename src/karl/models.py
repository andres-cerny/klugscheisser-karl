"""Database tables. Every document keeps its public address, its date and what kind of source it is."""

from __future__ import annotations

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBEDDING_DIM = 384
_WORDS = "immutable_unaccent(coalesce(title, '') || ' ' || text)"


class Base(DeclarativeBase):
    pass


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    athletes: Mapped[list[Athlete]] = relationship(back_populates="team", order_by="Athlete.full_name")


class Athlete(Base):
    __tablename__ = "athletes"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    position: Mapped[str | None] = mapped_column(String(40))
    number: Mapped[int | None]
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    team: Mapped[Team | None] = relationship(back_populates="athletes")
    aliases: Mapped[list[AthleteAlias]] = relationship(cascade="all, delete-orphan")


class AthleteAlias(Base):
    """All normalised spellings of a name (names.name_variants)."""

    __tablename__ = "athlete_aliases"
    athlete_id: Mapped[int] = mapped_column(ForeignKey("athletes.id", ondelete="CASCADE"), primary_key=True)
    alias: Mapped[str] = mapped_column(String(200), primary_key=True)


class Item(Base):
    """One stored document: match report, interview, profile, post."""

    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    source_name: Mapped[str] = mapped_column(String(100))
    source_kind: Mapped[str] = mapped_column(String(20))  # self | official | media | tabloid
    title: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # two layers: German word stems, and plain words for names and other languages
    search_tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(f"to_tsvector('german', {_WORDS}) || to_tsvector('simple', {_WORDS})", persisted=True),
    )
    athletes: Mapped[list[ItemAthlete]] = relationship(cascade="all, delete-orphan")
    __table_args__ = (Index("ix_items_tsv", "search_tsv", postgresql_using="gin"),)

    @property
    def caution(self) -> bool:
        return self.source_kind == "tabloid"


class ItemAthlete(Base):
    """Who a document names, and how sure the name match is."""

    __tablename__ = "item_athletes"
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), primary_key=True)
    athlete_id: Mapped[int] = mapped_column(ForeignKey("athletes.id", ondelete="CASCADE"), primary_key=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    athlete: Mapped[Athlete] = relationship()


class Embedding(Base):
    __tablename__ = "embeddings"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    model: Mapped[str] = mapped_column(String(100))
    vector: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    __table_args__ = (
        UniqueConstraint("item_id", "model"),
        Index(
            "ix_embeddings_hnsw",
            "vector",
            postgresql_using="hnsw",
            postgresql_ops={"vector": "vector_cosine_ops"},
        ),
    )


class CostLedger(Base):
    """One row per paid model call."""

    __tablename__ = "cost_ledger"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    purpose: Mapped[str] = mapped_column(String(30))
    usd: Mapped[float] = mapped_column(Float)
    access_key_id: Mapped[int | None] = mapped_column(ForeignKey("access_keys.id"))


class AccessKey(Base):
    """A colleague's personal key. Only the hash is stored; the key itself is shown once."""

    __tablename__ = "access_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    prefix: Mapped[str] = mapped_column(String(20))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    daily_cap_usd: Mapped[float | None] = mapped_column(Float)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
