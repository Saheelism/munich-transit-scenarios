"""Small networks with answers worked out by hand."""
import numpy as np
import pandas as pd
import pytest

from mts import access, scenarios
from mts.network import R_LAT, Network, merge_platforms, mode_of

COS = np.cos(np.radians(48.14))


def stops(**metres):
    """Stops placed east of a start point, in metres."""
    return pd.DataFrame([(n, n, 48.14, 11.5 + m / (R_LAT * COS)) for n, m in metres.items()], columns=["name", "station", "lat", "lon"])


def conn(rows):
    c = pd.DataFrame(rows, columns=["dep", "arr", "a", "b", "trip", "route", "mode"])
    return c.sort_values("dep").reset_index(drop=True)


def zones_at(net, idx, pop):
    s = net.stops.loc[idx]
    return pd.DataFrame({"lat": s.lat, "lon": s.lon, "pop": pop, "city": 1})


def reach(net, z, budgets, at=450.0):
    return access.reachable(net, z, budgets, access.Window(at, at + 1, 5))


@pytest.fixture
def line():
    """A -10 min- B -10 min- C, one train at 07:35 each way, stations 5 km apart."""
    return Network(stops(A=0, B=5000, C=10000), conn([
        (455, 465, 0, 1, 0, "S1", "R"), (465, 475, 1, 2, 0, "S1", "R"),
        (455, 465, 2, 1, 1, "S1", "R"), (465, 475, 1, 0, 1, "S1", "R")]))


def test_waiting_and_riding(line):
    z = zones_at(line, [0, 1, 2], [100, 10, 1])
    # leaving A at 07:30: wait 5, B after 15 min, C after 25 min
    r = reach(line, z, (14.0, 15.0, 24.0, 25.0))
    assert r[0].tolist() == [100, 110, 110, 111]


def test_transfer_needs_two_minutes():
    def two_lines(second_dep):
        return Network(stops(A=0, B=5000, C=10000), conn([(450, 460, 0, 1, 0, "U1", "U"), (second_dep, second_dep + 5, 1, 2, 1, "U2", "U")]))
    ok, missed = two_lines(462), two_lines(461)
    assert reach(ok, zones_at(ok, [0, 1, 2], [1, 1, 1]), (30.0,))[0, 0] == 3
    assert reach(missed, zones_at(missed, [0, 1, 2], [1, 1, 1]), (30.0,))[0, 0] == 2


def test_walk_between_stops():
    # B and D are 400 m apart: 400 x 1.3 / 80 = 6.5 min
    for dep, people in ((466.6, 3), (466.4, 2)):
        net = Network(stops(A=0, B=5000, D=5400, C=12000), conn([(450, 460, 0, 1, 0, "U1", "U"), (dep, dep + 5, 2, 3, 1, "U2", "U")]))
        assert reach(net, zones_at(net, [0, 1, 3], [1, 1, 1]), (30.0,))[0, 0] == people


def test_ride_to_a_stop_that_is_also_in_walking_range():
    # Origin at A can walk to B (700 m), but only the bus to B leaves enough time to walk on to D's far side
    net = Network(stops(A=0, B=700, D=1150), conn([(450, 452, 0, 1, 0, "X", "B")]))
    z = pd.DataFrame({"lat": 48.14, "lon": [11.5, 11.5 + 1900 / (R_LAT * COS)], "pop": [1, 1], "city": 1})
    # bus 2 min, walk B-D 7.3 min, D to the destination (750 m) 12.2 min
    assert reach(net, z, (21.4, 21.6))[0].tolist() == [1, 2]


def test_average_over_departures(line):
    # B is reached within 15 min when leaving at 07:30 but not at 07:25; the train is gone at 07:40
    z = zones_at(line, [0, 1], [100, 10])
    r = access.reachable(line, z, (15.0,), access.Window(445, 465, 5))
    assert r[0, 0] == pytest.approx(100 + 10 * 2 / 4)  # 07:30 and 07:35 of four departures


def test_closing_a_section_cuts_the_trip():
    net = Network(stops(A=0, B=5000, C=10000, D=15000), conn([
        (455, 460, 0, 1, 0, "S1", "R"), (460, 465, 1, 2, 0, "S1", "R"), (465, 470, 2, 3, 0, "S1", "R")]))
    z = zones_at(net, [0, 1, 2, 3], [1000, 100, 10, 1])
    assert reach(net, z, (30.0,))[:, 0].tolist() == [1111, 111, 11, 1]
    closed = scenarios.apply(net, [dict(type="close_section", lines=r"S\d+", stations=["B", "C"])])
    assert len(closed.conn) == 2 and closed.conn.trip.nunique() == 2
    assert reach(closed, z, (30.0,))[:, 0].tolist() == [1100, 100, 11, 1]
    assert len(net.conn) == 3  # the base network is unchanged


def test_extending_a_line_keeps_the_seat(line):
    step = dict(type="extend_line", line="S1", terminus="C", dwell=0.5, stations=[dict(name="E", lat=48.14, lon=11.5 + 15000 / (R_LAT * COS), minutes=4)])
    net = scenarios.apply(line, [step])
    out = net.conn[(net.conn.a == 2) & (net.conn.b == 3)].iloc[0]
    assert (out.dep, out.arr, out.trip) == (475.5, 479.5, 0)
    back = net.conn[(net.conn.a == 3) & (net.conn.b == 2)].iloc[0]
    assert (back.dep, back.arr, back.trip) == (450.5, 454.5, 1)
    z = zones_at(net, [0, 3], [1, 1])
    assert reach(net, z, (29.4, 29.5))[0].tolist() == [1, 2]


def test_new_line_runs_both_ways(line):
    net = scenarios.apply(line, [dict(type="add_line", line="X1", mode="B", headway=20, first=440, last=480, stations=[dict(stop="A", minutes=0), dict(stop="C", minutes=3)])])
    x = net.conn[net.conn.route == "X1"]
    assert len(x) == 4 and set(zip(x.a, x.b)) == {(0, 2), (2, 0)}


def test_wrong_names_are_reported(line):
    with pytest.raises(KeyError):
        scenarios.apply(line, [dict(type="close_section", lines="S1", stations=["A", "Nowhere"])])
    with pytest.raises(KeyError):
        line.at("Nowhere")


def test_stop_signs_are_merged_only_when_close():
    s = pd.DataFrame({"stop_id": ["1", "2", "3"], "stop_name": ["München, Laim", "Laim", "Laim"], "station": ["Laim"] * 3, "stop_lat": [48.14, 48.1403, 48.30], "stop_lon": [11.5] * 3})
    merged, number = merge_platforms(s)
    assert len(merged) == 2 and number["1"] == number["2"] != number["3"]


def test_zones_keep_everyone():
    pop = pd.DataFrame({"x": [50, 150, 250], "y": [50, 50, 50], "lat": [48.1, 48.1, 48.1], "lon": [11.5, 11.502, 11.504], "pop": [3, 9, 5], "city": [1, 1, 0]})
    z = access.zones(pop, 200)
    assert z["pop"].tolist() == [12, 5] and z.city.tolist() == [1, 0]
    assert z.lon[0] == pytest.approx(11.5015)


def test_route_types():
    assert [mode_of(t) for t in ("1", "402", "0", "900", "109", "2", "3", "700")] == list("UUTTRRBB")


def test_travel_times_by_hand(line):
    z = zones_at(line, [0, 1, 2], [100, 10, 1])
    t = access.travel_times(line, z, np.array([0]), access.Window(450, 451, 5))
    assert t[0].tolist() == [0, 15, 25]  # leaving A at 07:30: wait 5 minutes, then 10 or 20 on the train


def test_minutes_saved_by_hand(line):
    fast = Network(line.stops, conn([(455, 460, 0, 1, 0, "S1", "R"), (460, 465, 1, 2, 0, "S1", "R")]))  # B 5 and C 10 minutes earlier
    z = zones_at(line, [0, 1, 2], [100, 10, 40])
    r = access.minutes_saved([(line, fast)], z, [13.0], access.Window(450, 451, 5))
    b, c = 10 * np.exp(-15 / 13), 40 * np.exp(-25 / 13)
    assert r["saved"][0, 0, 0] == pytest.approx((5 * b + 10 * c) / (b + c), abs=1e-4)
    assert r["mean_time"][0, 0] == pytest.approx((15 * b + 25 * c) / (b + c), abs=1e-4)


def test_no_change_saves_nothing(line):
    z = zones_at(line, [0, 1, 2], [100, 10, 40])
    assert not access.minutes_saved([(line, line)], z, [8.0, 13.0], access.Window(450, 451, 5))["saved"].any()
