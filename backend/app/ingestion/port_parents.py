"""Terminal-level registry ports linked to the main port they belong to.

UN/LOCODE lists many places of one port complex as ports of their own (Doel, Lillo, Kallo and
Zandvliet are docks of Antwerpen; Europoort, Botlek and Maassluis are Rotterdam), and neither it
nor WPI says which main port they belong to. Port calls stay detected at the terminal; the link
only says which main port it is part of, so the API and the map show "Antwerpen" with "Doel" as
detail, and a leg between two terminals of one port is a shift inside it, not a voyage.

Two kinds of links, stored with their source in ``port_parents`` and, for each port call, with the
call in ``port_call_parents`` (as linked when the call was stored):

- **hand**: ``HAND_LINKS`` below, terminals outside the main port's geofence, each checked by
  hand on the chart;
- **inferred**: a port without a WPI harbour size of medium or large whose point lies inside the
  geofence of a large WPI harbour (size L) of the same country. Of several, the nearest. It is
  not registry data, and the API says so.
"""

import argparse
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from app.config import ROOT
from app.db.connection import read_rows
from app.db.writer import BatchWriter, fill_call_parents
from app.geo import SphereGrid, distance_m
from app.ingestion.port_corrections import active_ports, apply_corrections, merge_duplicates
from app.schemas import Port

logger = logging.getLogger(__name__)
REPORT_FILE = ROOT / "docs/PORT_PARENTS.md"

# Terminal -> main port, for terminals outside the main port's geofence.
HAND_LINKS = {
    # Houston Ship Channel
    "WPI:9170": "UN:USHOU",  # Baytown
    "WPI:9210": "UN:USHOU",  # Norsworthy
    # Port of Antwerp-Bruges, Antwerp docks and the left bank
    "UN:BEKOU": "UN:BEANR",  # Kallo
    "UN:BELIL": "UN:BEANR",  # Lillo
    "UN:BEBRT": "UN:BEANR",  # Berendrecht
    "UN:BEDEL": "UN:BEANR",  # Doel
    "UN:BEKDE": "UN:BEANR",  # Kieldrecht
    "UN:BEZVT": "UN:BEANR",  # Zandvliet
    # Port of Rotterdam
    "WPI:31120": "UN:NLRTM",  # Vlaardingen
    "UN:NLBOT": "UN:NLRTM",  # Botlek
    "WPI:31100": "UN:NLRTM",  # Maassluis
    "WPI:31085": "UN:NLRTM",  # Europoort
    "UN:NLHVH": "UN:NLRTM",  # Hoek van Holland
    # Hong Kong
    "UN:HKHKC": "UN:HKHKG",  # Kwai Chung
    # Singapore (the refinery islands Bukom, Sebarok and Jurong Island stay ports of their own)
    "UN:SGPPT": "UN:SGSIN",  # Pasir Panjang Terminal
    "UN:SGTPN": "UN:SGSIN",  # Tanjong Penjuru
    "UN:SGJUR": "UN:SGSIN",  # Jurong
    "UN:SGTUA": "UN:SGSIN",  # Tuas
}
PARENT_SIZE = "L"
CHILD_SIZES = (None, "S", "V")


@dataclass(frozen=True)
class Link:
    port_id: str
    parent_port_id: str
    link: str  # 'hand' or 'inferred'
    distance_m: float


def port_links(ports: list[Port]) -> dict[str, Link]:
    by_id = {port.port_id: port for port in ports}
    links = {
        child: Link(child, parent, "hand", round(distance_m(by_id[child], by_id[parent])))
        for child, parent in HAND_LINKS.items() if child in by_id and parent in by_id
    }
    parents = [port for port in ports if port.harbor_size == PARENT_SIZE]
    grid: SphereGrid[Port] = SphereGrid(max((p.geofence_radius_m for p in parents), default=0))
    for parent in parents:
        grid.add(parent.latitude, parent.longitude, parent)
    for port in ports:
        if port.port_id in links or port.harbor_size not in CHILD_SIZES:
            continue
        nearest = min(
            ((meters, parent.port_id) for parent in grid.near(port.latitude, port.longitude)
             if parent.country_code == port.country_code and parent.port_id != port.port_id
             and (meters := distance_m(port, parent)) < parent.geofence_radius_m),
            default=None,
        )
        if nearest:
            links[port.port_id] = Link(port.port_id, nearest[1], "inferred", round(nearest[0]))
    # A main port is never a terminal itself.
    return {child: link for child, link in links.items() if link.parent_port_id not in links}


def refresh_parents(writer: BatchWriter) -> dict[str, int]:
    """Rewrite ``port_parents`` from the registry and link the calls that have no parent yet."""
    ports = active_ports([Port.model_validate(r) for r in read_rows(writer.db,
                                                                    "SELECT * FROM ports")])
    links = sorted(port_links(ports).values(), key=lambda link: link.port_id)
    now = datetime.now(UTC).replace(tzinfo=None)

    def write(db: duckdb.DuckDBPyConnection) -> dict[str, int]:
        db.begin()
        try:
            db.execute("DELETE FROM port_parents")
            if links:
                db.executemany(
                    "INSERT INTO port_parents VALUES (?, ?, ?, ?, ?)",
                    [(k.port_id, k.parent_port_id, k.link, k.distance_m, now) for k in links],
                )
            calls = fill_call_parents(db)
            db.commit()
        except Exception:
            db.rollback()
            raise
        return {"links": len(links), "calls": calls}

    counts = writer.serialized(write)
    logger.info("Port parents: %(links)d links, %(calls)d calls linked", counts)
    return counts


def write_report(path: Path, ports: list[Port]) -> int:
    by_id = {port.port_id: port for port in ports}
    links = sorted(port_links(ports).values(),
                   key=lambda k: (by_id[k.parent_port_id].name, k.link, by_id[k.port_id].name))
    lines = [
        "# Terminal ports and their main port",
        "",
        "Generated by `app/ingestion/port_parents.py` from the registry (method in "
        "[DATA_SOURCES.md](DATA_SOURCES.md#terminal-ports-and-their-main-port)). `hand` links "
        "are checked by hand; `inferred` links (a small port inside a large port's geofence) "
        "are not registry data.",
        "",
        f"{sum(k.link == 'hand' for k in links)} hand links, "
        f"{sum(k.link == 'inferred' for k in links)} inferred links.",
        "",
        "| Main port | Terminal | Link | Distance (m) |",
        "| --- | --- | --- | ---: |",
    ]
    for k in links:
        lines.append(f"| `{k.parent_port_id}` {by_id[k.parent_port_id].name} | `{k.port_id}` "
                     f"{by_id[k.port_id].name} | {k.link} | {k.distance_m:.0f} |")
    path.write_text("\n".join(lines) + "\n")
    return len(links)


def main() -> None:
    parser = argparse.ArgumentParser(description="List terminal ports and their main port.")
    parser.add_argument("--database", type=Path, required=True,
                        help="a read-only copy of the hot buffer")
    parser.add_argument("--output", type=Path, default=REPORT_FILE)
    args = parser.parse_args()
    db = duckdb.connect(str(args.database), read_only=True)
    try:
        registry = [Port.model_validate(r) for r in read_rows(db, "SELECT * FROM ports")]
    finally:
        db.close()
    ports = apply_corrections(merge_duplicates(registry))
    print(f"{write_report(args.output, ports)} links written to {args.output}")


if __name__ == "__main__":
    main()
