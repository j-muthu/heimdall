from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import BigInteger, Text, String, Float, JSON
from typing import Optional, Dict
from database import Base

# mapping the nodes & edges tables in our db to classes with ORM


# Node - street intersection/other point
class Node(Base):
    __tablename__ = "nodes"

    # PK -- OSM node ID
    # BigInteger because ID is very large
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    # Coordinates (Important to find start/end points)
    lat: Mapped[float] = mapped_column(Float, nullable=False)  # latitude
    lon: Mapped[float] = mapped_column(Float, nullable=False)  # longitude


# Edge = Distance in between two nodes (i.e. streets)
class Edge(Base):
    __tablename__ = "edges"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Start/End Nodes
    # We use BigInteger because OSM IDs are > 2 billion
    u_node: Mapped[int] = mapped_column(BigInteger, nullable=False)
    v_node: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # other characterisitcs
    length: Mapped[float] = mapped_column(nullable=False)
    total_crime: Mapped[int] = mapped_column(default=0)
    highway_type: Mapped[Optional[str]] = mapped_column(String(50))
    is_lit: Mapped[bool] = mapped_column(default=False)
    # type of crime
    crime_breakdown: Mapped[Dict[str, int]] = mapped_column(JSON, default=dict)

    # visualisation data
    name: Mapped[Optional[str]] = mapped_column(String(255))
    geometry: Mapped[Optional[str]] = mapped_column(Text)
