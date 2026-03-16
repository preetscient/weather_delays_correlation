"""
Docstring for weather_delays_correlation.ingest_ceda_rainfall

Set the following variables: 
- county_switch = 0 for all counties
- county_switch = 1 for a particular subset of the list of counties
    AND set the list county_select = to the chosen subset of all counties.
    - Currently, county_select = ['west-yorkshire']

- locswitch = 0 for all locations
- locswitch = 1 for a particular subset of stations
    - Currently, station_subset = ['00516_bradford','00534_bramham']

[ ] How are tables combined? Is there a better way to do this?
[ ] Change url in generate_counties to use BASE_URL and BASE_PATH
[ ] Correct logic: If locswitch = 1, county_switch should also be equal to 1.
    - Can think about how to expand this further for combinations of counties and stations.

[ ] ingest_files shoule be broken up into two functions, one to read each file into a df and a second function to concatenate into one larger df.
"""


import pandas as pd

import requests
from bs4 import BeautifulSoup
import re

from ceda_utils import setup_credentials, get_weather_data

BASE_URL = "https://data.ceda.ac.uk" #N.B. This is different to the domain for downloading files
BASE_PATH = "/badc/ukmo-midas-open/data/uk-hourly-rain-obs/dataset-version-202507" #Path to the larger dataset
COUNTY_SELECT = ["west-yorkshire"]
STATION_SUBSET = ["00516_bradford", "00534_bramham"]
DATE_START = pd.Timestamp("2022-05-01 00:00:00")
DATE_END = pd.Timestamp("2022-05-30 23:59:59")
OUTPUT_PATH = "./rainfall.csv"


def generate_counties():
    url = f"{BASE_URL}{BASE_PATH}"
    html  = requests.get(url, timeout = 30).text
    soup = BeautifulSoup(html, 'html.parser')

    all_counties = []
    county_switch = 1 # Set 1 for chosen subset of counties, 0 for all counties
    clist = [] # Counties to include when ingesting CEDA files

    for a in soup.select("a[href]"): #Iterate over 
        href = a["href"]
        if href.startswith(BASE_PATH):
            county = href.removeprefix(BASE_PATH).strip("/")
            if county and "/" not in county:
                all_counties.append(county)
    
    all_counties = sorted(all_counties)

    if county_switch == 0:
        clist = all_counties
    elif county_switch == 1:
        clist = COUNTY_SELECT

    print(clist)
    return clist

def generate_locs(clist):
    locswitch = 1
    datlinks = []
    local_stations = []

    for county in clist:
        county_url = f"{BASE_URL}{BASE_PATH}/{county}"
        html = requests.get(county_url, timeout=30).text
        soup = BeautifulSoup(html, 'html.parser')

        station_prefix = f"{BASE_PATH}/{county}/"

        for a in soup.select("a[href]"):
            href = a["href"]
            if not href.startswith(station_prefix):
                continue
            
            station = href.removeprefix(station_prefix).strip("/")

            if station and "/" not in station:
                local_stations.append(station)

                if locswitch == 1 and station not in STATION_SUBSET:
                    pass
                else:
                    datlinks.append(                         
                    {"county": county,
                    "station": station,
                    "station_url": f"{BASE_URL}{href}",
                    "qc_version_1_url": f"{BASE_URL}{BASE_PATH}/{county}/{station}/qc-version-1",
                    })
    # local_stations = sorted(local_stations)
    print(local_stations)
    print(datlinks)
    return local_stations, datlinks

def is_valid_file(href, county, station):
    return (
        "dap.ceda.ac.uk" in href
        and f"/{county}/{station}/qc-version-1/" in href
        and href.endswith(".csv?download=1")
    )

def inspect_weather_file(file_url, token):
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.get(file_url, headers=headers)

    if response.status_code != 200:
        raise RuntimeError(
            f"Server responded with error code {response.status_code}: {response.text[:500]}"
        )

    decoded_content = response.content.decode("utf8")
    decoded_content = decoded_content.replace("\r\n", "\n")
    preview = decoded_content[:500]

    if "\ndata\n" not in decoded_content:
        raise RuntimeError(
            "Unexpected CEDA response format: missing '\\ndata\\n' marker. "
            f"Response preview:\n{preview}"
        )

    header, data = decoded_content.split("\ndata\n", maxsplit=1)

    if "\nend data\n" not in data:
        raise RuntimeError(
            "Unexpected CEDA response format: missing '\\nend data\\n' marker. "
            f"Response preview:\n{preview}"
        )

    match = re.search(r"^observation_station,[^,]+,([^\n]+)$", header, re.MULTILINE)
    if match is None:
        raise RuntimeError(
            "Could not find observation station in CEDA header. "
            f"Header preview:\n{header[:500]}"
        )

    return decoded_content


def filter_weather_data(df, county, station, source_file):
    df = df.copy()
    df["ob_end_time"] = pd.to_datetime(df["ob_end_time"], errors="coerce")
    df["county"] = county
    df["station"] = station
    df["source_file"] = source_file
    return df.loc[
        df["station"].isin(STATION_SUBSET)
        & df["ob_end_time"].between(DATE_START, DATE_END)
    ].copy()


def load_existing_output(path=OUTPUT_PATH):
    try:
        df = pd.read_csv(path)
    except FileNotFoundError:
        return pd.DataFrame()

    if "Unnamed: 0" in df.columns:
        df = df.drop(columns=["Unnamed: 0"])

    if "ob_end_time" in df.columns:
        df["ob_end_time"] = pd.to_datetime(df["ob_end_time"], errors="coerce")

    return df


def merge_output(existing_df, new_df):
    if new_df.empty:
        return existing_df.copy()

    if existing_df.empty:
        merged_df = new_df.copy()
    else:
        incoming_sources = set(new_df["source_file"].dropna().unique())
        keep_existing = existing_df.loc[
            ~existing_df["source_file"].isin(incoming_sources)
        ].copy()
        merged_df = pd.concat([keep_existing, new_df], ignore_index=True)

    dedupe_columns = [
        "ob_end_time",
        "weather_station",
        "station",
        "source_file",
    ]
    available_dedupe_columns = [
        column for column in dedupe_columns if column in merged_df.columns
    ]
    if available_dedupe_columns:
        merged_df = merged_df.drop_duplicates(
            subset=available_dedupe_columns,
            keep="last",
        )

    sort_columns = [
        column
        for column in ["weather_station", "ob_end_time", "source_file"]
        if column in merged_df.columns
    ]
    if sort_columns:
        merged_df = merged_df.sort_values(sort_columns).reset_index(drop=True)

    return merged_df


def ingest_files(links,token):
    all_dfs = []
    seen = set()

    for entry in links:
        county = entry["county"]
        station = entry["station"]
        qc_url = entry["qc_version_1_url"]

        html = requests.get(qc_url, timeout=30).text
        soup = BeautifulSoup(html, 'html.parser')

        for a in soup.select("a[href]"):
            href = a["href"]

            if not is_valid_file(href, county, station):
                continue
            
            if href in seen:
                continue
            
            seen.add(href)

            file_url = href
            fname = href.split("/")[-1]
            # .replace("?download=1","")

            if fname and "/" not in fname: 
            # and fname.endswith(".csv?download=1"):
                file_url = href
                # file_url = urljoin("https://dap.ceda.ac.uk",href)

                try:
                    inspect_weather_file(file_url, token)
                    df = get_weather_data(file_url, token)
                    df = filter_weather_data(df, county, station, fname)
                    if df.empty:
                        continue
                    all_dfs.append(df)
                    print(f"Ingested {fname}")

                except Exception as e:
                    print(f"Failed to ingest {fname}: {e}")
            
        if all_dfs:
            combined_df = pd.concat(all_dfs, ignore_index = True)
        else:
            combined_df = pd.DataFrame()
            
    return combined_df

def main():
    ceda_token = setup_credentials() #Obtain token, refresh if needed

    clist = generate_counties() # List of counties to include
    stations, datalinks = generate_locs(clist) #List of stations to include

    existing_rainfall_df = load_existing_output()
    rainfall_delta_df = ingest_files(datalinks,ceda_token) #Ingest files from CEDA as DataFrames and combine into one.
    rainfall_df = merge_output(existing_rainfall_df, rainfall_delta_df)
    
    print(rainfall_df.head())
    print(rainfall_df.shape)
    rainfall_df.to_csv(OUTPUT_PATH, index=False)

if __name__ == "__main__":
    main()
    
        
    
