"""Every query on the registry tables, in one place.

These functions know SQL and nothing about HTTP. A missing row is None (or False), and a
broken database rule raises IntegrityError; the routes turn those into 404, 409 or 422.
Each function works on a connection the caller opened with db.connect(), so the caller
decides what belongs to one transaction.
"""

from sqlalchemy import Connection, Select, Table, delete, insert, select, update

from tables import farms, plot_photos, plots


def public_columns(table: Table) -> list:
    """Every column except the hidden `seq`, which the API never returns."""
    return [column for column in table.c if column.name != "seq"]


def fetch_all(conn: Connection, query: Select) -> list[dict]:
    """Every row of a query, as dicts."""
    return [dict(row) for row in conn.execute(query).mappings().all()]


def fetch_one(conn: Connection, query: Select) -> dict | None:
    """The first row of a query as a dict, or None if there is none."""
    row = conn.execute(query).mappings().first()
    return None if row is None else dict(row)


# --- Any table with an `id` -------------------------------------------------


def list_rows(conn: Connection, table: Table) -> list[dict]:
    """Every row of a table, in insertion order."""
    return fetch_all(conn, select(*public_columns(table)).order_by(table.c.seq))


def get_row(conn: Connection, table: Table, row_id: str) -> dict | None:
    """One row by id, or None."""
    return fetch_one(conn, select(*public_columns(table)).where(table.c.id == row_id))


def row_exists(conn: Connection, table: Table, row_id: str, *, lock: bool = False) -> bool:
    """True if the table has a row with this id.

    `lock=True` also locks the row (FOR SHARE) until the transaction ends, so nobody
    can delete it meanwhile. SQLite ignores the lock.
    """
    query = select(table.c.id).where(table.c.id == row_id)
    if lock:
        query = query.with_for_update(read=True)
    return conn.execute(query).first() is not None


# --- Farms ------------------------------------------------------------------


def insert_farm(conn: Connection, farm: dict) -> None:
    """Add a farm."""
    conn.execute(insert(farms).values(farm))


def rename_farm(conn: Connection, farm_id: str, name: str) -> None:
    """Set a farm's name, its only changeable field."""
    conn.execute(update(farms).where(farms.c.id == farm_id).values(name=name))


def delete_farm(conn: Connection, farm_id: str) -> None:
    """Delete a farm. IntegrityError if it still has plots."""
    conn.execute(delete(farms).where(farms.c.id == farm_id))


# --- Plots ------------------------------------------------------------------


def list_plots(conn: Connection, farm_id: str | None = None) -> list[dict]:
    """All plots in insertion order, or only one farm's."""
    query = select(*public_columns(plots)).order_by(plots.c.seq)
    if farm_id is not None:
        query = query.where(plots.c.farm_id == farm_id)
    return fetch_all(conn, query)


def insert_plot(conn: Connection, plot: dict) -> None:
    """Add a plot. IntegrityError if its name is taken on the farm or a reference is unknown."""
    conn.execute(insert(plots).values(plot))


def update_plot(conn: Connection, plot_id: str, changes: dict) -> None:
    """Write only the given fields. IntegrityError for the same reasons as insert_plot."""
    conn.execute(update(plots).where(plots.c.id == plot_id).values(changes))


def delete_plot(conn: Connection, plot_id: str) -> None:
    """Delete a plot, and with it its photo row (ON DELETE CASCADE)."""
    conn.execute(delete(plots).where(plots.c.id == plot_id))


def lock_plot(conn: Connection, plot_id: str) -> dict | None:
    """The plot's id and farm_id, locked FOR UPDATE until the transaction ends, or None.

    An exclusive lock: any other change to this plot waits. SQLite ignores the lock;
    it is only for local work (O63).
    """
    return fetch_one(conn, select(plots.c.id, plots.c.farm_id).where(plots.c.id == plot_id).with_for_update())


# --- Plot photos ------------------------------------------------------------


def get_photo(conn: Connection, plot_id: str) -> dict | None:
    """The S3 key and content type of a plot's photo, or None if it has no photo."""
    query = select(plot_photos.c.key, plot_photos.c.content_type).where(plot_photos.c.plot_id == plot_id)
    return fetch_one(conn, query)


def replace_photo(conn: Connection, photo: dict) -> None:
    """Store a plot's photo row, in place of any earlier one."""
    conn.execute(delete(plot_photos).where(plot_photos.c.plot_id == photo["plot_id"]))
    conn.execute(insert(plot_photos).values(photo))
