# Who gains from the U5 to Pasing?

[![Tests](https://github.com/Saheelism/munich-transit-scenarios/actions/workflows/site.yml/badge.svg)](https://github.com/Saheelism/munich-transit-scenarios/actions/workflows/site.yml)

**Interactive map: [saheelism.github.io/munich-transit-scenarios](https://saheelism.github.io/munich-transit-scenarios/)**

Munich is extending the U5 by 3.8 km from Laimer Platz to Pasing. This project asks two planning questions:

1. Who can reach more of the city once the line opens?
2. How much does it help when the S-Bahn trunk line (Stammstrecke) between Pasing and Ostbahnhof is closed?

It uses the full public timetable, census data on a 100 m grid and a door-to-door routing model written for this project.

![Two maps of Munich. The gain from the U5 extension is concentrated around the new stations on a normal day and spreads across the west and centre during a trunk line closure.](results/u5_gain.png)

## Results

Measure: how many residents a person can reach within 45 minutes, door to door, on a weekday morning. Averages are weighted by where Munich's residents live.

| | People within 45 min, city average | Change |
|---|---:|---:|
| Today | 1,152,500 | |
| With the U5 to Pasing | 1,157,800 | +5,300 (+0.5%) |
| Trunk line closed | 1,093,100 | −59,400 (−5.2%) |
| Trunk line closed, with the U5 to Pasing | 1,105,900 | −46,600 (−4.0%) |

- **Strong local effect, small city-wide effect.** The 36,000 people living within 800 m of the new stations gain 110,000 people in reach (+10%). The city average is +0.5%.
- **The line is worth about 2.4 times as much during a trunk line closure** as on a normal day (+12,800 against +5,300).
- **It makes up 12 to 22% of the closure's loss.** The upper value assumes a train every 5 minutes and a 7-minute run. With a train every 10 minutes it is 15%; with a run 3 minutes slower it is 12%.
- **Areas with weaker access today gain more on a normal day:** +7,500 in the weakest fifth of the city against +1,000 in the best-connected fifth.

All numbers are in [`results/summary.json`](results/summary.json), and the values for each area are in `results/zones.csv.gz`.

## Method

1. **Network.** The MVV timetable (GTFS) for Wednesday 13 January 2027, cut to Munich and its inner suburbs: 3,936 platforms and stops and 166,437 stop-to-stop connections between 06:00 and 11:00. Platforms stay separate, so the walk between them counts when changing.
2. **People.** Zensus 2022 residents on a 100 m grid, grouped into 13,738 squares of 200 m (2.31 million residents, 1.48 million of them in the city).
3. **Routing.** A connection scan ([Dibbelt et al., 2013](https://doi.org/10.1007/978-3-642-38527-8_6)) from every square: walk up to 800 m, wait, ride, change (at least 2 minutes), walk. It runs for 12 departure times from 07:30 to 08:25 and the results are averaged, so waiting time counts.
4. **Scenarios.** [`config/scenarios.yaml`](config/scenarios.yaml) describes each change to the network. Three building blocks are available: extend a line, close a section and add a new line.
5. **Checks.** Unit tests use small networks with answers worked out by hand. A second, independently written algorithm (Dijkstra) must give the same result for a random sample of places on the real network. It found a mistake in the first version of the router, which is now fixed and has its own test.

## Assumptions and limits

- **Crowding is ignored.** During a closure the U5 would be very full, so the real benefit would be smaller.
- **The closure is a worst case:** no replacement buses. Regional trains, S7 and S20 keep running.
- **The bus and tram network stays as it is today,** although it will probably be adapted when the U5 opens.
- **The 7-minute run from Laimer Platz to Pasing is an estimate.** Station positions are read from the city's plans; the distances (1,129 m to Baumschule Laim, then 1,525 m to Am Knie) come from the [longitudinal section](https://ubahnbau-muenchen.de/sites/default/files/2024-05/B3_2a-L%C3%A4ngsschnitt-2.pdf).
- **The timetable includes construction works:** most S-Bahn trains from Pasing towards the centre skip Laim.
- **Residents stand in for destinations.** Jobs, schools and shops would give a different picture.
- Walking uses straight-line distance × 1.3 at 4.8 km/h. Stairs and escalators are not included. Trains run on time.

## Run it

```bash
pip install -e '.[test]'
pytest                 # about 30 seconds
python -m mts run      # all scenarios, about 5 minutes on two cores
```

The study-area data is included in `data/`. The workflow *Prepare data* rebuilds it from the original sources for another date. To test your own idea, add a scenario to `config/scenarios.yaml`:

```yaml
- type: add_line
  line: X99
  mode: B
  headway: 10
  stations:
    - { stop: Studentenstadt, minutes: 0 }
    - { stop: Olympiazentrum, minutes: 12 }
```

| Path | Content |
|---|---|
| `src/mts/extract.py` | cuts the raw data to the study area |
| `src/mts/network.py` | stops, connections, walking links |
| `src/mts/scenarios.py` | changes to the network |
| `src/mts/access.py` | routing and accessibility |
| `src/mts/run.py`, `figures.py` | results, maps, data for the web page |
| `web/index.html` | the interactive page |

## Data and licences

- Timetable: Münchner Verkehrs- und Tarifverbund GmbH (MVV), GTFS, CC BY 4.0, downloaded 29 December 2026.
- Population: © Statistisches Bundesamt (Destatis), Zensus 2022, own processing.
- City boundary: © OpenStreetMap contributors, ODbL 1.0.
- Code: MIT.

A student project by Saheel Khirodkar (M.Sc. Transportation Systems, TU Munich), developed with AI assistance (Claude Code). Not affiliated with MVV, MVG or the City of Munich.
