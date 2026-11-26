"""Collect active Zillow listings (for sale + for rent) per state from the search map.

    python zillow_collect.py CA TX FL NY --proxies proxies.txt

proxies.txt: one proxy per line, ip:port:user:pass.
One request at a time. A proxy does PER_PROXY requests, cools down COOL_MIN minutes, and the
next one takes over; a blocked proxy rests REST_MIN minutes. Stop and restart any time: it resumes.

Output in ./out/
    <STATE>_<sale|rent>.jsonl       every listing as Zillow returned it
    <STATE>_<sale|rent>_urls.csv    listing_url, zpid, status, price, units
    counts.csv                      per state: Zillow's total, collected, requests, MB
"""
import argparse
import csv
import json
import math
import pathlib
import random
import re
import time

from curl_cffi import requests

API = "https://www.zillow.com/async-create-search-page-state"
CAP = 500            # one map request returns about this many listings
PER_PROXY = 50       # requests before handing over to the next proxy (one IP was blocked at ~100)
COOL_MIN = 60        # minutes a proxy cools down after its PER_PROXY requests
REST_MIN = 30        # minutes a blocked proxy rests
DELAY = (2.5, 4.5)   # seconds between requests
OFF = {"value": False}
FILTERS = {
    "sale": {"sortSelection": {"value": "globalrelevanceex"}},
    "rent": {"sortSelection": {"value": "priorityscore"}, "isForRent": {"value": True},
             "isForSaleByAgent": OFF, "isForSaleByOwner": OFF, "isNewConstruction": OFF,
             "isComingSoon": OFF, "isAuction": OFF, "isForSaleForeclosure": OFF},
}
OUT = pathlib.Path(__file__).parent / "out"


class Pool:
    """Hands out one proxy at a time and counts requests and bytes."""

    def __init__(self, path):
        lines = [l.strip() for l in open(path) if l.strip()] if path else [None]
        self.items = [{"proxy": self.url(l), "session": None, "used": 0, "rest": 0} for l in lines]
        self.i = self.requests = self.bytes = 0
        self.warm = "https://www.zillow.com/"

    @staticmethod
    def url(line):
        if not line:
            return None
        ip, port, user, password = line.split(":")
        return f"http://{user}:{password}@{ip}:{port}"

    def pick(self):
        while True:
            now, n = time.time(), len(self.items)
            for k in range(n):
                if self.items[(self.i + k) % n]["rest"] <= now:
                    self.i = (self.i + k) % n
                    return self.items[self.i]
            wait = min(p["rest"] for p in self.items) - now
            print(f"  all proxies resting, waiting {wait / 60:.0f} min", flush=True)
            time.sleep(wait + 1)

    def send(self, p, method, url, **kw):
        time.sleep(random.uniform(*DELAY))
        self.requests += 1
        try:
            r = p["session"].request(method, url, timeout=40, **kw)
        except Exception as e:
            return type(e).__name__, None
        self.bytes += len(r.content)
        return r.status_code, r

    def request(self, method, url, **kw):
        """Send through the current proxy; on a block, rest that proxy and retry with the next."""
        while True:
            p = self.pick()
            status = 200
            if p["session"] is None:       # new session: open a normal page first, like a browser
                proxies = {"http": p["proxy"], "https": p["proxy"]} if p["proxy"] else None
                p["session"] = requests.Session(impersonate="chrome", proxies=proxies)
                status, _ = self.send(p, "GET", self.warm)
            if status == 200:
                status, r = self.send(p, method, url, **kw)
            if status == 200:
                p["used"] += 1
                if p["used"] % PER_PROXY == 0:     # done its share: cool down, the next one takes over
                    p["rest"] = time.time() + COOL_MIN * 60
                return r
            print(f"  proxy {self.i + 1}/{len(self.items)}: {status}, resting {REST_MIN} min", flush=True)
            p["rest"], p["session"] = time.time() + REST_MIN * 60, None


def search(pool, box, cat, region=None):
    """One search. Returns (Zillow's total for the box, the listings it returned)."""
    query = {"pagination": {}, "isMapVisible": True, "isListVisible": True, "mapBounds": box,
             "mapZoom": max(5, min(20, round(math.log2(1400 / (box["east"] - box["west"]))))),
             "filterState": FILTERS[cat]}
    if region:
        query["regionSelection"] = [{"regionId": region, "regionType": 2}]
    d = pool.request(
        "PUT", API,
        json={"searchQueryState": query, "wants": {"cat1": ["mapResults"], "cat2": ["total"]},
              "requestId": 2, "isDebugRequest": False},
        headers={"accept": "*/*", "content-type": "application/json",
                 "origin": "https://www.zillow.com", "referer": pool.warm},
    ).json()
    return d["categoryTotals"]["cat1"]["totalResultCount"], d["cat1"]["searchResults"]["mapResults"]


def split(box):
    mx, my = (box["west"] + box["east"]) / 2, (box["south"] + box["north"]) / 2
    return [{"west": w, "east": e, "south": s, "north": n}
            for w, e in ((box["west"], mx), (mx, box["east"]))
            for s, n in ((box["south"], my), (my, box["north"]))]


def lid(rec):
    return str(rec.get("zpid") or rec.get("buildingId") or rec.get("lotId") or rec.get("detailUrl"))


def units(rec):
    return rec["unitCount"] if isinstance(rec.get("unitCount"), int) else 1


def state_of(rec):
    return rec.get("addressState") or ((rec.get("hdpData") or {}).get("homeInfo") or {}).get("state")


def state_info(pool, st):
    """Zillow's region id and map box for a state, read once from the state's page."""
    cache = OUT / "states.json"
    known = json.loads(cache.read_text()) if cache.exists() else {}
    if st not in known:
        text = pool.request("GET", pool.warm).text
        rid = re.search(r'"regionSelection":\[\{"regionId":(\d+),"regionType":2\}\]', text)
        box = re.search(r'"mapBounds":\{"west":(-?[\d.]+),"east":(-?[\d.]+),"south":(-?[\d.]+),"north":(-?[\d.]+)\}', text)
        known[st] = {"region": int(rid.group(1)),
                     "box": dict(zip(("west", "east", "south", "north"), map(float, box.groups())))}
        cache.write_text(json.dumps(known))
    return known[st]


def collect(pool, st, cat, info):
    """Split the state's box until each piece fits in one request. Saves after every box."""
    job_file, data_file = OUT / f"{st}_{cat}.job.json", OUT / f"{st}_{cat}.jsonl"
    r0, b0 = pool.requests, pool.bytes
    seen = {}
    if job_file.exists():
        job = json.loads(job_file.read_text())
        for line in data_file.open(encoding="utf-8"):
            rec = json.loads(line)
            seen[lid(rec)] = units(rec)
    else:
        total, _ = search(pool, info["box"], cat, info["region"])
        job = {"todo": [info["box"]], "zillow_total": total, "requests": 0, "bytes": 0}
        data_file.write_text("")
    with data_file.open("a", encoding="utf-8") as f:
        while job["todo"]:
            box = job["todo"][-1]
            total, results = search(pool, box, cat, info["region"])   # only this state, not its neighbours
            job["todo"].pop()
            if total > CAP and box["east"] - box["west"] > 1e-4:
                job["todo"] += split(box)
            else:
                for rec in results:        # the box is a rectangle, so drop neighbouring states
                    if state_of(rec) == st and lid(rec) not in seen:
                        seen[lid(rec)] = units(rec)
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
            job["requests"] += pool.requests - r0
            job["bytes"] += pool.bytes - b0
            r0, b0 = pool.requests, pool.bytes
            job_file.write_text(json.dumps(job))
            if job["requests"] % 25 < 2:
                print(f"  {st} {cat}: {len(seen)} of {job['zillow_total']}, {len(job['todo'])} boxes left, "
                      f"{job['requests']} requests", flush=True)
    job.update(records=len(seen), units=sum(seen.values()))
    job_file.write_text(json.dumps(job))
    return job


def write_reports(st, cat):
    with open(OUT / f"{st}_{cat}_urls.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["listing_url", "zpid", "status", "price", "units"])
        for line in (OUT / f"{st}_{cat}.jsonl").open(encoding="utf-8"):
            r = json.loads(line)
            url = r.get("detailUrl") or ""
            w.writerow(["https://www.zillow.com" + url if url.startswith("/") else url, r.get("zpid", ""),
                        r.get("rawHomeStatusCd") or r.get("statusType", ""), r.get("price", ""), units(r)])
    with open(OUT / "counts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["state", "category", "zillow_total", "records", "units", "coverage_%", "requests",
                    "MB_uncompressed"])
        for p in sorted(OUT.glob("*.job.json")):
            j = json.loads(p.read_text())
            if "records" in j:
                s, c = p.name.split(".")[0].split("_")
                # Zillow's map total counts a rental building's units but a for-sale building once
                got = j["units"] if c == "rent" else j["records"]
                w.writerow([s, c, j["zillow_total"], j["records"], j["units"],
                            round(100 * got / j["zillow_total"], 1) if j["zillow_total"] else "",
                            j["requests"], round(j["bytes"] / 1e6, 1)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("states", nargs="*", default=["CA", "TX", "FL", "NY"])
    ap.add_argument("--proxies", help="file with ip:port:user:pass per line (omit to use this machine's IP)")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    pool = Pool(args.proxies)
    for st in (s.upper() for s in args.states):
        pool.warm = f"https://www.zillow.com/{st.lower()}/"
        info = state_info(pool, st)
        for cat in ("sale", "rent"):
            job = collect(pool, st, cat, info)
            write_reports(st, cat)
            print(f"{st} {cat}: {job['records']} records ({job['units']} units) of Zillow's "
                  f"{job['zillow_total']}, {job['requests']} requests, {job['bytes'] / 1e6:.0f} MB", flush=True)


if __name__ == "__main__":
    main()
