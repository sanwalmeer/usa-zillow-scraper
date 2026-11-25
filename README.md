# Zillow Active Listings Collector

Collects every **active** Zillow listing (for sale and for rent) in a US state from the site's
search map, with rotating proxies, automatic resume and a built-in coverage check.

It is written for the case where you need the listings that are on the market *now*.
Sitemap-based URL lists contain every home in the country, most of them off-market, so a scraper
fed from them spends most of its requests and proxy bandwidth on pages that are not listings.

## Results

Delaware, run through rotating proxies:

| Category | Collected | Zillow's own total | Coverage | Requests |
|---|---|---|---|---|
| For sale | 4,957 | 4,959 | 99.96% | 57 |
| For rent | 2,980 units | 2,980 | 100% | 38 |

No duplicates, no off-market homes, about 7 minutes for the whole state.

## How it works

Zillow's map search returns at most about 500 listings per request, together with the total
number of listings inside the requested area. The collector uses that total to split the map
only where it has to:

1. Ask for the whole state's bounding box.
2. If the box holds more than 500 listings, split it into four and ask again for each part.
3. When a box holds 500 or fewer, save everything it returned.

Dense cities end up as many small boxes and empty countryside is covered by a few large ones,
so there are no county, zip-code or price-range lists to maintain. One request returns around
100 listings on average, each with URL, status, price, address, beds, baths, area and coordinates.

Because Zillow reports its own total for the state, the collector can state its coverage for
every run instead of assuming it.

## Features

- **Proxy rotation.** One request at a time. Each proxy sends a fixed number of requests, cools
  down, and the next one takes over. A blocked proxy is rested and its request is retried on
  another proxy.
- **Resume.** Progress is saved after every box. Stop the script at any point and run the same
  command again.
- **Clean per-state data.** A bounding box also covers parts of neighbouring states; those
  records are dropped, so states never overlap.
- **Coverage report.** `counts.csv` compares what was collected with Zillow's total, and records
  the requests and megabytes used per state.

## Usage

```
pip install -r requirements.txt
python zillow_collect.py CA TX FL NY --proxies proxies.txt
```

`proxies.txt` has one proxy per line in the form `ip:port:user:pass` (see `proxies.example.txt`).
Without `--proxies` the script uses the machine's own IP, which Zillow blocks after roughly 100
search requests.

## Output

Everything is written to `out/`:

| File | Content |
|---|---|
| `<STATE>_<sale\|rent>.jsonl` | every listing exactly as Zillow returned it |
| `<STATE>_<sale\|rent>_urls.csv` | `listing_url, zpid, status, price, units` |
| `counts.csv` | per state and category: Zillow's total, records, units, coverage, requests, MB |

## Settings

At the top of `zillow_collect.py`:

| Name | Default | Meaning |
|---|---|---|
| `CAP` | 500 | listings one map request returns |
| `PER_PROXY` | 50 | requests a proxy sends before it cools down |
| `COOL_MIN` | 60 | minutes a proxy cools down after its share |
| `REST_MIN` | 30 | minutes a blocked proxy rests |
| `DELAY` | 2.5–4.5 s | pause between requests |

## Limitations

- Apartment buildings and new-construction communities come back as one record with a unit
  count, not one record per unit. Getting each unit's own URL needs one more request per building.
- The proxy limits are conservative values taken from a small number of test runs, not measured
  thresholds.
- The megabyte figure is the uncompressed response size, so it overstates what a proxy provider bills.
- The search endpoint is not a documented API and can change without notice.

## Responsible use

Use this for research and analysis of publicly visible listing data. Check Zillow's terms of use
and the law that applies to you, keep the request rate low, and do not republish the data.

## Requirements

Python 3.10+ and [`curl_cffi`](https://github.com/lexiforest/curl_cffi).
