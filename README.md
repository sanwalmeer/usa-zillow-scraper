# USA Scraper: Zillow Active Listings

Collects every **active** Zillow listing (for sale and for rent) in a US state from the site's
search map, with rotating proxies, automatic resume and a built-in coverage check.

## The problem

The project needed the homes that are on the market *now*. The existing scraper took its URLs
from Zillow's sitemaps, and after weeks of scraping the results looked large but were mostly useless:

- A sitemap lists **every home in the country**, whether or not it is for sale or rent.
- About nine out of ten scraped pages were off-market homes with no listing on them.
- Only a few percent of the real active market had been covered.
- Most of the paid proxy bandwidth had gone to pages nobody needed.

The scraper itself worked. The mistake was upstream, in where the URLs came from.

## What I found

1. **Search only returns active listings.** Zillow's map search shows homes that are for sale or
   for rent, so off-market homes cannot enter the list in the first place.
2. **One search request returns up to about 500 listings**, each with URL, status, price,
   address, beds, baths, area and coordinates. A detail page returns one.
3. **Every search response includes the total for the requested area.** That number tells the
   collector when an area is too big for one request, and it gives a ground truth to check
   coverage against.
4. **One IP is blocked after roughly 100 search requests**, even with a few seconds between them.
   The block is on the IP, not the session, so cookies do not help and proxies are required.
5. **Part of the "USA" proxy pool was not in the USA.** Checking the exit country of each proxy
   showed that 20 of 58 exited from other countries and 3 did not answer. Only US exits are used.
6. **Zillow counts buildings differently per category.** For rentals its total counts every unit
   in a building; for sales a building counts once. Coverage has to be measured accordingly.

## The solution

Split the map only where it has to be split:

1. Ask for the whole state's bounding box.
2. If the box holds more than 500 listings, split it into four and ask again for each part.
3. When a box holds 500 or fewer, save everything it returned.

Dense cities end up as many small boxes and empty countryside is covered by a few large ones,
so there are no county, zip-code or price-range lists to build or maintain. The requests are
spread over the proxies so that no IP comes near the limit, and progress is saved after every
box so a run can be stopped and continued.

## Results

Delaware, run through rotating proxies:

| Category | Collected | Zillow's own total | Coverage | Requests |
|---|---|---|---|---|
| For sale | 4,957 | 4,959 | 99.96% | 57 |
| For rent | 2,980 units | 2,980 | 100% | 38 |

No duplicates, no off-market homes, about 7 minutes for the whole state. One request returned
around 100 listings on average, against one listing per request for detail-page scraping.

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
Without `--proxies` the script uses the machine's own IP, which gets blocked quickly.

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
