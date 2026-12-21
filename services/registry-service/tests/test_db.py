"""Database tests: call repository.py directly, without HTTP, on an empty database.

They answer what an API test can't show clearly: is what we write what we read back, and
which rules does the database itself enforce? The same tests run on SQLite and PostgreSQL.

On PostgreSQL an IntegrityError ends the transaction, so it is always a test's last query.
"""

import datetime

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import IntegrityError

import repository
from seed import SEED_ROWS
from tables import crops, emitters, farms, plots, soils

NORTH = {"id": "farm-north", "name": "North"}
SOUTH = {"id": "farm-south", "name": "South"}


@pytest.fixture
def two_farms(conn) -> None:
    """The catalogues and two farms: what a plot needs before it can be stored."""
    for table in (crops, soils, emitters):
        conn.execute(insert(table), SEED_ROWS[table.name])
    repository.insert_farm(conn, NORTH)
    repository.insert_farm(conn, SOUTH)


def make_plot(plot_id: str = "plot-1", **changes) -> dict:
    """A valid plot row on the North farm, with any fields replaced."""
    plot = {
        "id": plot_id,
        "farm_id": NORTH["id"],
        "name": "Block A",
        "area_m2": 1000.5,
        "crop_id": "tomato",
        "planting_date": datetime.date(2026, 3, 1),
        "soil_id": "loam",
        "row_spacing_m": 1.5,
        "emitter_spacing_m": 0.4,
        "emitter_id": "dripnet-pc-1.0",
        "lat": 31.25,
        "lon": 34.79,
    }
    plot.update(changes)
    return plot


def make_photo(plot_id: str, content_type: str = "image/png") -> dict:
    """A valid photo row for a plot."""
    return {"plot_id": plot_id, "key": f"{NORTH['id']}/{plot_id}/photo", "content_type": content_type}


# --- Any table with an `id` -------------------------------------------------


@pytest.mark.parametrize("table", [crops, soils, emitters], ids=lambda table: table.name)
def test_catalogue_round_trip(conn, two_farms, table):
    """Every catalogue row comes back as stored, in insertion order, without `seq`."""
    rows = SEED_ROWS[table.name]
    assert repository.list_rows(conn, table) == rows
    assert repository.get_row(conn, table, rows[-1]["id"]) == rows[-1]


@pytest.mark.parametrize("table", [crops, soils, emitters, farms, plots], ids=lambda table: table.name)
def test_empty_table(conn, table):
    """No rows is an empty list, and an unknown id is None."""
    assert repository.list_rows(conn, table) == []
    assert repository.get_row(conn, table, "nothing") is None


@pytest.mark.parametrize("lock", [False, True])
def test_row_exists(conn, two_farms, lock):
    """True for a stored id, False for an unknown one, with or without the lock."""
    assert repository.row_exists(conn, farms, NORTH["id"], lock=lock) is True
    assert repository.row_exists(conn, farms, "nothing", lock=lock) is False


# --- Farms ------------------------------------------------------------------


def test_farm_round_trip(conn):
    """A farm comes back as stored, including Hebrew text and mixed case."""
    farm = {"id": "farm-1", "name": "חוות הצפון North"}
    repository.insert_farm(conn, farm)
    assert repository.get_row(conn, farms, "farm-1") == farm


def test_farms_are_listed_in_insertion_order(conn):
    """The order is by insertion, not by id or name."""
    stored = [{"id": i, "name": n} for i, n in [("c", "beta"), ("a", "Alpha"), ("b", "alpha")]]
    for farm in stored:
        repository.insert_farm(conn, farm)
    assert repository.list_rows(conn, farms) == stored


def test_rename_farm_changes_only_that_farm(conn, two_farms):
    """The other farm keeps its name."""
    repository.rename_farm(conn, NORTH["id"], "Renamed")
    assert repository.list_rows(conn, farms) == [{**NORTH, "name": "Renamed"}, SOUTH]


def test_delete_farm_removes_only_that_farm(conn, two_farms):
    """The other farm stays."""
    repository.delete_farm(conn, NORTH["id"])
    assert repository.list_rows(conn, farms) == [SOUTH]


def test_farm_with_plots_cannot_be_deleted(conn, two_farms):
    """The plots' foreign key refuses it."""
    repository.insert_plot(conn, make_plot())
    with pytest.raises(IntegrityError):
        repository.delete_farm(conn, NORTH["id"])


def test_farm_id_is_unique(conn, two_farms):
    """Two farms can't share an id."""
    with pytest.raises(IntegrityError):
        repository.insert_farm(conn, {**NORTH, "name": "Another name"})


@pytest.mark.parametrize("field", ["id", "name"])
def test_farm_field_is_required(conn, field):
    """A farm without an id or a name is refused."""
    farm = {key: value for key, value in NORTH.items() if key != field}
    with pytest.raises(IntegrityError):
        repository.insert_farm(conn, farm)


# --- Plots ------------------------------------------------------------------


def test_plot_round_trip(conn, two_farms):
    """Every field comes back with the same value and type, the date as a date."""
    plot = make_plot()
    repository.insert_plot(conn, plot)
    stored = repository.get_row(conn, plots, "plot-1")
    assert stored == plot
    assert type(stored["planting_date"]) is datetime.date


def test_list_plots_in_insertion_order_and_by_farm(conn, two_farms):
    """All plots, one farm's plots, and an unknown farm's (none)."""
    first = make_plot("z", name="beta")
    second = make_plot("a", name="Alpha", farm_id=SOUTH["id"])
    third = make_plot("m", name="alpha")
    for plot in (first, second, third):
        repository.insert_plot(conn, plot)
    assert repository.list_plots(conn) == [first, second, third]
    assert repository.list_plots(conn, NORTH["id"]) == [first, third]
    assert repository.list_plots(conn, "nothing") == []


def test_plot_name_is_unique_on_its_farm(conn, two_farms):
    """A second plot with the same name on the farm is refused."""
    repository.insert_plot(conn, make_plot("plot-1"))
    with pytest.raises(IntegrityError):
        repository.insert_plot(conn, make_plot("plot-2"))


def test_same_plot_name_on_another_farm_is_allowed(conn, two_farms):
    """The name rule is per farm."""
    repository.insert_plot(conn, make_plot("plot-1"))
    repository.insert_plot(conn, make_plot("plot-2", farm_id=SOUTH["id"]))
    assert len(repository.list_plots(conn)) == 2


def test_plot_names_that_differ_only_in_case_are_different(conn, two_farms):
    """Both databases compare names exactly, so 'Block A' does not take 'block a'."""
    repository.insert_plot(conn, make_plot("plot-1", name="Block A"))
    repository.insert_plot(conn, make_plot("plot-2", name="block a"))
    assert [plot["name"] for plot in repository.list_plots(conn, NORTH["id"])] == ["Block A", "block a"]


@pytest.mark.parametrize("field", ["farm_id", "crop_id", "soil_id", "emitter_id"])
def test_plot_with_an_unknown_reference_is_refused(conn, two_farms, field):
    """The farm, crop, soil and emitter must exist."""
    with pytest.raises(IntegrityError):
        repository.insert_plot(conn, make_plot(**{field: "nothing"}))


@pytest.mark.parametrize("field", list(make_plot()))
def test_plot_field_is_required(conn, two_farms, field):
    """A plot missing any one of its fields is refused."""
    plot = make_plot()
    del plot[field]
    with pytest.raises(IntegrityError):
        repository.insert_plot(conn, plot)


def test_update_plot_writes_only_the_given_fields(conn, two_farms):
    """The other fields, and the other plots, keep their values."""
    other = make_plot("plot-2", name="Block B")
    repository.insert_plot(conn, make_plot())
    repository.insert_plot(conn, other)
    changes = {"area_m2": 42.0, "planting_date": datetime.date(2026, 4, 2)}
    repository.update_plot(conn, "plot-1", changes)
    assert repository.list_plots(conn) == [make_plot(**changes), other]


@pytest.mark.parametrize("changes", [{"name": "Block B"}, {"farm_id": "nothing"}], ids=["name taken", "unknown farm"])
def test_update_plot_that_breaks_a_rule_is_refused(conn, two_farms, changes):
    """An update follows the same rules as an insert."""
    repository.insert_plot(conn, make_plot())
    repository.insert_plot(conn, make_plot("plot-2", name="Block B"))
    with pytest.raises(IntegrityError):
        repository.update_plot(conn, "plot-1", changes)


def test_lock_plot(conn, two_farms):
    """The plot's id and farm, or None. That the lock makes others wait is in test_photo.py."""
    repository.insert_plot(conn, make_plot())
    assert repository.lock_plot(conn, "plot-1") == {"id": "plot-1", "farm_id": NORTH["id"]}
    assert repository.lock_plot(conn, "nothing") is None


# --- Plot photos ------------------------------------------------------------


@pytest.fixture
def two_plots(conn, two_farms) -> None:
    """Two plots, each with a PNG photo."""
    for plot_id in ("plot-1", "plot-2"):
        repository.insert_plot(conn, make_plot(plot_id, name=plot_id))
        repository.replace_photo(conn, make_photo(plot_id))


def test_photo_round_trip(conn, two_plots):
    """The key and content type come back as stored; no photo is None."""
    photo = make_photo("plot-1")
    assert repository.get_photo(conn, "plot-1") == {"key": photo["key"], "content_type": "image/png"}
    assert repository.get_photo(conn, "nothing") is None


def test_replace_photo_replaces_only_that_plots_photo(conn, two_plots):
    """The other plot keeps its photo."""
    repository.replace_photo(conn, make_photo("plot-1", "image/webp"))
    assert repository.get_photo(conn, "plot-1")["content_type"] == "image/webp"
    assert repository.get_photo(conn, "plot-2")["content_type"] == "image/png"


def test_delete_plot_removes_only_that_plot_and_its_photo(conn, two_plots):
    """The photo row goes with its plot; the other plot and photo stay."""
    repository.delete_plot(conn, "plot-1")
    assert [plot["id"] for plot in repository.list_plots(conn)] == ["plot-2"]
    assert repository.get_photo(conn, "plot-1") is None
    assert repository.get_photo(conn, "plot-2") is not None


def test_photo_of_an_unknown_plot_is_refused(conn):
    """A photo row needs a stored plot."""
    with pytest.raises(IntegrityError):
        repository.replace_photo(conn, make_photo("nothing"))
