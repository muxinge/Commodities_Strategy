"""Client for the authenticated ERCOT Public API (https://api.ercot.com).

Credentials come from environment variables, never from files in this repo:
ERCOT_API_USERNAME, ERCOT_API_PASSWORD, ERCOT_API_SUBSCRIPTION_KEY.
Register free at https://apiexplorer.ercot.com and subscribe to the Public API.

forecast_zip() returns a zip with one CSV whose columns match the MIS
forecast reports, so ercot_forecast.parse_report works on either source.
"""
import io
import json
import os
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pandas as pd

BASE_URL = "https://api.ercot.com/api/public-reports"
TOKEN_URL = ("https://ercotb2c.b2clogin.com/ercotb2c.onmicrosoft.com/"
             "B2C_1_PUBAPI-ROPC-FLOW/oauth2/v2.0/token")
CLIENT_ID = "fec253ea-0d06-4272-a5e6-b478baeecd70"
PAGE_SIZE = 5000
# kind -> (path, value field in API, MIS column names used by parse_report)
ENDPOINTS = {
    "load": ("np3-565-cd/lf_by_model_weather_zone", "systemTotal",
             ("DeliveryDate", "HourEnding", "SystemTotal")),
    "wind": ("np4-732-cd/wpp_hrly_avrg_actl_fcast", "STWPFSystemWide",
             ("DELIVERY_DATE", "HOUR_ENDING", "STWPF_SYSTEM_WIDE")),
    "solar": ("np4-737-cd/spp_hrly_avrg_actl_fcast", "STPPFSystemWide",
              ("DELIVERY_DATE", "HOUR_ENDING", "STPPF_SYSTEM_WIDE")),
}


class ErcotApi:
    def __init__(self, username=None, password=None, subscription_key=None):
        self.username = username or os.environ.get("ERCOT_API_USERNAME")
        self.password = password or os.environ.get("ERCOT_API_PASSWORD")
        self.key = subscription_key or os.environ.get("ERCOT_API_SUBSCRIPTION_KEY")
        if not (self.username and self.password and self.key):
            raise RuntimeError("Set ERCOT_API_USERNAME, ERCOT_API_PASSWORD and ERCOT_API_SUBSCRIPTION_KEY")
        self._token = None
        self._token_expires = 0.

    def token(self):
        if self._token and time.time() < self._token_expires - 60:
            return self._token
        body = urlencode({
            "username": self.username, "password": self.password, "grant_type": "password",
            "scope": f"openid {CLIENT_ID} offline_access", "client_id": CLIENT_ID,
            "response_type": "id_token"}).encode()
        reply = json.loads(urlopen(Request(TOKEN_URL, data=body), timeout=45).read())
        self._token = reply["id_token"]
        self._token_expires = time.time() + int(reply.get("expires_in", 3600))
        return self._token

    def get(self, path, **params):
        """Fetch every page of a report; returns a DataFrame keyed by API field names."""
        frames, page = [], 1
        while True:
            query = urlencode({**params, "page": page, "size": PAGE_SIZE})
            request = Request(f"{BASE_URL}/{path}?{query}", headers={
                "Authorization": f"Bearer {self.token()}", "Ocp-Apim-Subscription-Key": self.key})
            try:
                reply = json.loads(urlopen(request, timeout=60).read())
            except HTTPError as error:
                if error.code == 429:  # documented limit: 30 requests per minute
                    time.sleep(5)
                    continue
                raise
            names = [f["name"] for f in reply["fields"]]
            frames.append(pd.DataFrame(reply["data"], columns=names))
            if page >= reply["_meta"]["totalPages"]:
                return pd.concat(frames, ignore_index=True)
            page += 1


def forecast_zip(api, kind, target_date, as_of):
    """Latest forecast posted at/before as_of for each hour of target_date.

    Returns (zip bytes, latest posted time as UTC Timestamp). Posted times from
    the API are Central wall-clock; ambiguous fall-back times fail loudly.
    """
    path, value, (date_col, hour_col, value_col) = ENDPOINTS[kind]
    day = pd.Timestamp(target_date).strftime("%Y-%m-%d")
    frame = api.get(path, deliveryDateFrom=day, deliveryDateTo=day)
    if frame.empty:
        raise ValueError(f"API returned no {kind} forecast for {day}")
    if kind == "load":
        # Only the forecast model ERCOT currently uses.
        frame = frame[frame["inUseFlag"].astype(bool)]
    posted = pd.to_datetime(frame["postedDatetime"]).dt.tz_localize(
        "America/Chicago", ambiguous="NaT", nonexistent="NaT")
    if posted.isna().any():
        raise ValueError(f"Ambiguous/nonexistent {kind} posted time")
    frame = frame.assign(posted=posted.dt.tz_convert("UTC"))
    frame = frame[frame.posted <= as_of]
    if frame.empty:
        raise ValueError(f"No {kind} forecast posted before {as_of}")
    frame = frame.sort_values("posted").drop_duplicates(["hourEnding", "DSTFlag"], keep="last")
    hours = frame["hourEnding"].map(lambda h: h if ":" in str(h) else f"{int(h):02d}:00")
    out = pd.DataFrame({
        date_col: pd.to_datetime(frame["deliveryDate"]).dt.strftime("%m/%d/%Y"),
        hour_col: hours,
        value_col: frame[value],
        "DSTFlag": frame["DSTFlag"].map(lambda f: "Y" if f in (True, "Y", "true") else "N"),
    })
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(f"{kind}_api.csv", out.to_csv(index=False))
    return buffer.getvalue(), frame.posted.max()
