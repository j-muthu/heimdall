from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import BigInteger, Text, String, Float, JSON
from typing import Optional, Dict
from database import Base

# Setting up nodes & edges as relations in our db


# Node = A specific coordinate, usually an intersection.
class Node(Base):
    __tablename__ = "nodes"

    # OSM Node ID (Primary Key)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    # Coordinates (Important to find start/end points)
    lat: Mapped[float] = mapped_column(Float, nullable=False)  # latitude
    lon: Mapped[float] = mapped_column(Float, nullable=False)  # longitude


# Edge = Distance in between two nodes
class Edge(Base):
    __tablename__ = "edges"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Topology (Start/End Nodes)
    # We use BigInteger because OSM IDs are > 2 billion
    u_node: Mapped[int] = mapped_column(BigInteger, nullable=False)
    v_node: Mapped[int] = mapped_column(BigInteger, nullable=False)

    # Raw Metrics (these are for the pathfinding algorithms later)
    length: Mapped[float] = mapped_column(nullable=False)
    total_crime: Mapped[int] = mapped_column(default=0)

    # Crime breakdown like {"burglary": 5, "drugs": 1}
    crime_breakdown: Mapped[Dict[str, int]] = mapped_column(JSON, default=dict)

    # Infrastructure Data (i.e., light or type of road)
    highway_type: Mapped[Optional[str]] = mapped_column(String(50))
    is_lit: Mapped[bool] = mapped_column(default=False)

    # Visualization Metadata
    name: Mapped[Optional[str]] = mapped_column(String(255))
    geometry: Mapped[Optional[str]] = mapped_column(Text)
