"""Shared reference data: pathogens, taxonomy, geography, species."""
from geoalchemy2 import Geography
from sqlalchemy import Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Pathogen(Base):
    __tablename__ = "pathogens"
    id: Mapped[str] = mapped_column(String(60), primary_key=True)  # slug e.g. "influenza-a"
    name: Mapped[str] = mapped_column(String(200))
    pathogen_type: Mapped[str] = mapped_column(String(40))  # virus | bacterium | parasite | fungus | amr
    description: Mapped[str] = mapped_column(String(500), default="")


class PathogenTaxonomy(Base):
    __tablename__ = "pathogen_taxonomy"
    id: Mapped[int] = mapped_column(primary_key=True)
    pathogen_id: Mapped[str] = mapped_column(ForeignKey("pathogens.id", ondelete="CASCADE"), index=True)
    rank: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))


class GeographicArea(Base):
    __tablename__ = "geographic_areas"
    __table_args__ = (Index("ix_areas_centroid", "centroid", postgresql_using="gist"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # e.g. US, US-CA, US-06037, SYN-R1
    name: Mapped[str] = mapped_column(String(200))
    level: Mapped[str] = mapped_column(String(20))  # country | state | county | district | region
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    centroid = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True)
    population: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(default=False)


class AnimalSpecies(Base):
    __tablename__ = "animal_species"
    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    common_name: Mapped[str] = mapped_column(String(120))
    scientific_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    category: Mapped[str] = mapped_column(String(40), default="domestic")  # domestic | wild | poultry
