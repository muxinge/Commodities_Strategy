import re, urllib.request, pandas as pd
SECTORS = {"Residential": "n3010", "Commercial": "n3020", "Industrial": "n3035"}
STATES = {"Texas": "tx", "New Mexico": "nm"}
def _fetch(code):
    h = urllib.request.urlopen(f"https://www.eia.gov/dnav/ng/hist/{code}m.htm", timeout=30).read().decode("utf8", "ignore")
    out = {}
    for y, r in re.findall(r"<tr>\s*<td class='B4'>&nbsp;&nbsp;(\d{4})</td>(.*?)</tr>", h, re.S):
        for m, c in enumerate(re.findall(r"<td class='B3'>(.*?)</td>", r), 1):
            c = c.replace(",", "").strip()
            if re.fullmatch(r"[\d.]+", c):
                out[pd.Timestamp(int(y), m, 1)] = float(c) / 1000  # MMcf -> Bcf
    return pd.Series(out)
def load_history():
    d = {f"{s} {k}": _fetch(c + t + "2") for s, t in STATES.items() for k, c in SECTORS.items()}
    return pd.DataFrame(d).sort_index()
