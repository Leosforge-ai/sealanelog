# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb>=1.4"]
# ///
"""SeaLaneLog coverage study, step 1: aggregate a DuckDB copy into small CSV tables.

Read-only, never touches the live database: pass a *copy or backup* of hot_buffer.duckdb.
The connection is read-only, 1 GB memory, 2 threads, spill on the disk named by --spill.
Outputs contain no MMSI and no vessel data: 0.05 degree cell counts, gap endpoints, port counts.

    uv run sealanelog_coverage_extract.py --db <copy>/hot_buffer.duckdb --out <cache dir> \
        --spill <dir on the main disk>
"""
import argparse
import json
from pathlib import Path

import duckdb

CELL = 20  # cells per degree: 0.05 degree, about 5.5 km in latitude
GAP_MIN_H = 3.0  # a track gap: at least 3 h between two fixes of one ship ...
GAP_MIN_KM = 15.0  # ... over at least 15 km ...
GAP_MIN_KN = 3.0  # ... so the ship was really sailing (implied speed), not lying still


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--spill", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    Path(a.spill).mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(a.db, read_only=True)
    con.execute("SET memory_limit='1GB'")
    con.execute("SET threads=2")
    con.execute(f"SET temp_directory='{a.spill}'")

    def dump(sql: str, name: str) -> None:
        con.execute(f"COPY ({sql}) TO '{out / name}' (HEADER, DELIMITER ',')")
        print(name, con.execute(f"select count(*) from read_csv('{out / name}')").fetchone()[0])

    meta = con.execute(
        "select min(ts), max(ts), count(*), count(distinct mmsi) from silver_ais_positions"
    ).fetchone()
    srcs = con.execute(
        "select source, count(*), count(distinct mmsi) from silver_ais_positions group by 1"
    ).fetchall()
    vmeta = con.execute("select count(*), min(departure_ts), max(arrival_ts) from voyages").fetchone()
    (out / "meta.json").write_text(json.dumps({
        "silver_from": str(meta[0]), "silver_to": str(meta[1]), "silver_rows": meta[2],
        "silver_ships": meta[3],
        "sources": {s: {"rows": n, "ships": m} for s, n, m in srcs},
        "voyages": vmeta[0], "voyages_from": str(vmeta[1]), "voyages_to": str(vmeta[2]),
        "cell_per_degree": CELL,
    }, indent=1))

    # 1. received positions on a 0.05 degree grid, per source: rows, distinct ships, distinct days
    dump(f"""select source, cast(floor(latitude*{CELL}) as int) lat_i,
                    cast(floor(longitude*{CELL}) as int) lon_i,
                    count(*) positions, count(distinct mmsi) ships,
                    count(distinct cast(ts as date)) n_days
             from silver_ais_positions
             where latitude between -90 and 90 and longitude between -180 and 180
             group by 1,2,3""", "grid.csv")

    # 2. track gaps, one chunk of ships at a time (window over 48 M rows does not fit 1 GB)
    con.execute("drop table if exists gaps_all")
    con.execute("""create temp table gaps_all(mmsi bigint, src0 varchar, src1 varchar, t0 timestamp,
        t1 timestamp, lat0 double, lon0 double, lat1 double, lon1 double, dt_h double,
        km double, kn double)""")
    for k in range(24):
        con.execute(f"""
        insert into gaps_all
        with p as (
          select mmsi, ts, latitude la, longitude lo, source, record_kind,
                 lead(ts) over w t1, lead(latitude) over w la1, lead(longitude) over w lo1,
                 lead(source) over w s1, lead(record_kind) over w k1
          from silver_ais_positions where mmsi % 24 = {k}
          window w as (partition by mmsi order by ts)
        ), g as (
          select *, date_diff('second', ts, t1)/3600.0 dt_h,
                 6371.0088*2*asin(sqrt(pow(sin(radians(la1-la)/2),2)
                   + cos(radians(la))*cos(radians(la1))*pow(sin(radians(lo1-lo)/2),2))) km
          from p where t1 is not null
        )
        select mmsi, source, s1, ts, t1, la, lo, la1, lo1, dt_h, km, km/1.852/dt_h
        from g where dt_h >= {GAP_MIN_H} and km >= {GAP_MIN_KM} and km/1.852/dt_h >= {GAP_MIN_KN}
          and record_kind <> 'heartbeat' and k1 <> 'heartbeat'""")

    # Gold gap segments (legs stamped by the route repair), with end coordinates from Silver
    con.execute("""create temp table seg as
      select v.mmsi, r.voyage_id, r.gap_fill,
             json_extract_string(s.value,'$.method') method, json_extract_string(s.value,'$.reason') reason,
             cast(json_extract_string(s.value,'$.start') as timestamp) t0,
             cast(json_extract_string(s.value,'$.end') as timestamp) t1,
             cast(json_extract(s.value,'$.direct_km') as double) direct_km,
             cast(json_extract(s.value,'$.filled_km') as double) filled_km
      from voyage_repairs r join voyages v using(voyage_id),
           json_each(r.segments) s""")
    con.execute("""create temp table gaps as
      select g.*, s.method, s.reason, s.filled_km, s.direct_km
      from gaps_all g left join seg s on s.mmsi=g.mmsi
        and abs(date_diff('second', s.t0, g.t0)) <= 2""")
    dump("""select src0, src1, t0, dt_h, lat0, lon0, lat1, lon1, km, kn,
                   coalesce(method,'none') gold_method, coalesce(reason,'') gold_reason, filled_km
            from gaps""", "gaps.csv")

    # end coordinates of every Gold gap segment: the fix at its start and at its end
    con.execute("""create temp table segpos(voyage_id varchar, t0 timestamp, t1 timestamp, method varchar,
        reason varchar, direct_km double, filled_km double, lat0 double, lon0 double,
        lat1 double, lon1 double)""")
    for k in range(24):
        con.execute(f"""
        insert into segpos
        with sk as (select * from seg where mmsi % 24 = {k}
                    and t0 >= (select min(ts) from silver_ais_positions)),
        pk as (select mmsi, date_trunc('second', ts) sec, latitude la, longitude lo
               from silver_ais_positions where mmsi % 24 = {k}
                 and mmsi in (select mmsi from sk))
        select s.voyage_id, s.t0, s.t1, s.method, s.reason, s.direct_km, s.filled_km,
               a.la, a.lo, b.la, b.lo
        from sk s join pk a on a.mmsi=s.mmsi and a.sec=date_trunc('second', s.t0)
                  join pk b on b.mmsi=s.mmsi and b.sec=date_trunc('second', s.t1)""")
    dump("select * from segpos", "gold_segments.csv")

    dump("""select coalesce(method,'') method, coalesce(reason,'') reason, count(*) segments,
                   sum(direct_km) direct_km, sum(filled_km) filled_km,
                   count(distinct voyage_id) legs
            from seg where t0 >= (select min(ts) from silver_ais_positions)
            group by 1,2""", "gold_segments_by_reason.csv")

    # 3. Gold legs: one row per leg with origin/destination port, gap stamp, coverage
    dump("""select v.departure_ts, v.arrival_ts, v.actual_sailed_km, v.ais_coverage_pct,
                   po.latitude olat, po.longitude olon, pd.latitude dlat, pd.longitude dlon,
                   coalesce(r.gap_fill,'none') gap_fill, coalesce(r.filled_km,0) filled_km,
                   coalesce(r.filled_share,0) filled_share, r.voyage_id is not null has_gap,
                   (select count(*) from seg s where s.voyage_id=v.voyage_id) gap_segments
            from voyages v join ports po on po.port_id=v.origin_port_id
              join ports pd on pd.port_id=v.dest_port_id
              left join voyage_repairs r using(voyage_id)""", "legs.csv")

    # 4. Ports with a harbour size, and how many positions / port calls we hold in the period
    dump("""select p.port_id, p.name, p.country_code, p.latitude, p.longitude, p.harbor_size,
                   (select count(*) from port_calls c where c.port_id=p.port_id
                      and c.arrival_ts >= (select min(ts) from silver_ais_positions)) calls
            from ports p where p.harbor_size in ('L','M')""", "ports_lm.csv")

    dump("""select source, day, count(*) cells, sum(positions) positions
            from agg_an_coverage_day group by 1,2 order by 1,2""", "coverage_day.csv")


if __name__ == "__main__":
    main()
