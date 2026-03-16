'''
\ingest_HSP_delays.py
- Pulls punctuality metrics from the HSP API for a fixed set of routes and writes these to a .csv file.
- Queries: https://hsp-prod.rockshore.net/api/v1/serviceMetrics
- Currently:
    - Preset routes are: KGX --> LDS and LDS --> BDQ
    - Dates are: 22-05-01 to 22-05-30
[ ]    - Time windows 0000-0300, 0300-0600, 0600-1000 are used to 

- HSP-output.csv has columns:
    ['date','departure_rail_station_crs','destination_rail_station_crs','service_count_total',
    'service_count_ontime']

---
N.B. Calling the HSP API has been resulting in lots of HTTP 504 errrors, to circumvent this/speed up the process:
- If a request is too large or times out, a time window is split and the script tries smaller windows instead.
- Any already completed (date, from, to) rows are skipped.
- Network failures and 502/503/504 responses are retried.
---    

'''

import os
import random
import time

import pandas as pd
import requests
from requests.auth import HTTPBasicAuth
from requests.exceptions import ConnectionError, HTTPError, ReadTimeout

USERNAME = os.environ["NR_USERNAME"]
PASSWORD = os.environ["NR_PASSWORD"]

BASE_URL = "https://hsp-prod.rockshore.net/api/v1"
HEADERS = {"Content-Type": "application/json"}
routes = [
    {"from_crs": "KGX", "to_crs": "LDS"},{"from_crs": "LDS", "to_crs": "BDQ"}
]

date_start = "2022-05-01"
date_end = "2022-05-30"
output_path = "HSP_output.csv"
failed_jobs_path = "HSP_failed_jobs.csv"
connect_timeout = 30 # Max time in seconds to wait for the API connection to restart
read_timeout = 180 # Max time in seconds to wait for the API to send back data
max_retries = 4 # No. of times to retry a failed API request
retryable_status_codes = {502, 503, 504} # HTTP errors that should trigger a retry.
request_spacing_seconds = 0.5 # Pause between successful requests to avoid sending them too quickly.
save_every_n_rows = 5 # Save to .csv after every 5 new rows.
time_windows = [ # Time ranges for script queries for each day.
    ("0000", "0300"),
    ("0300", "0600"),
    ("0600", "1000"),
]
min_window_minutes = 60 # Smallest allowed window size when splitting large windows.
output_columns = [ 
    "date",
    "departure_rail_station_crs",
    "destination_rail_station_crs",
    "service_count_total",
    "service_count_ontime",
]

'''
- Creates a 'runtime' error
- Inspects exc.status_code or exc.can_split
'''
class ServiceMetricsFetchError(RuntimeError):
    
    def __init__(self, message, status_code=None, can_split=False):
        super().__init__(message) # Save main error message for printing
        self.status_code = status_code # Attach HTTP status code
        self.can_split = can_split #Suggestion to split into smaller time windows

'''
Convert dates into day-category strings for the HSP API
'''
def get_days_filter(service_date):
    weekday = pd.Timestamp(service_date).dayofweek #Convert input date to a pd timestamp, get a day of the week
    if weekday < 5:
        return "WEEKDAY"
    if weekday == 5:
        return "SATURDAY"
    return "SUNDAY"

'''
- Load any previously saved output .csv and clean it for reuse.
- Returns an empty df if one doesn't exist.
'''
def load_existing_output(path=output_path):
    if not os.path.exists(path): 
        return pd.DataFrame(columns=output_columns)

    df = pd.read_csv(path)
    if "Unnamed: 0" in df.columns: # Drop the extra index column if it was accidentally saved to the CSV.
        df = df.drop(columns=["Unnamed: 0"])
    
    for column in output_columns: # Add any missing expected columns for a consistent structure
        if column not in df.columns:
            df[column] = pd.NA
    
    df = df[output_columns].copy()  # only keep the expected output columns.
    return df.dropna(
        subset=[
            "date",
            "departure_rail_station_crs",
            "destination_rail_station_crs",
        ],
        how="any",
    )

def save_output(df, path=output_path): # Clean and save output df to a .csv file
    df = df[output_columns].copy()
    df.sort_values(
        ["date", "departure_rail_station_crs", "destination_rail_station_crs"]
    ).to_csv(path, index=False)


def save_failed_jobs(failed_jobs, path=failed_jobs_path):
    pd.DataFrame(
        failed_jobs,
        columns=["date", "departure_rail_station_crs", "destination_rail_station_crs"],
    ).to_csv(path, index=False)


def hhmm_to_minutes(hhmm):
    return int(hhmm[:2]) * 60 + int(hhmm[2:])

def minutes_to_hhmm(total_minutes):
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours:02d}{minutes:02d}"

def split_time_window(from_time, to_time):
    start_minutes = hhmm_to_minutes(from_time)
    end_minutes = hhmm_to_minutes(to_time)
    duration_minutes = end_minutes - start_minutes
    if duration_minutes <= min_window_minutes:
        return None

    midpoint_minutes = start_minutes + (duration_minutes // 2)
    midpoint_minutes -= midpoint_minutes % 60
    if midpoint_minutes <= start_minutes or midpoint_minutes >= end_minutes:
        return None

    midpoint_time = minutes_to_hhmm(midpoint_minutes)
    return [(from_time, midpoint_time), (midpoint_time, to_time)]


def fetch_service_metrics(from_crs, to_crs, date, from_time="0000", to_time="1000"):
    payload = {
        "from_loc": from_crs,
        "to_loc": to_crs,
        "from_time": from_time,
        "to_time": to_time,
        "from_date": date,
        "to_date": date,
        "days": get_days_filter(date),
    }

    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                f"{BASE_URL}/serviceMetrics",
                auth=HTTPBasicAuth(USERNAME, PASSWORD),
                headers=HEADERS,
                json=payload,
                timeout=(connect_timeout, read_timeout),
            )
            response.raise_for_status()
            time.sleep(request_spacing_seconds)
            return response.json()
        except (ReadTimeout, ConnectionError) as exc:
            if attempt == max_retries:
                raise ServiceMetricsFetchError(
                    f"Failed to fetch service metrics for {from_crs} -> {to_crs} on {date} "
                    f"after {max_retries} attempts",
                    can_split=True,
                ) from exc
            wait_seconds = min(90, 10 * (2 ** (attempt - 1))) + random.uniform(0, 1)
            print(
                f"{type(exc).__name__} for {from_crs} -> {to_crs} on {date}. "
                f"Retrying in {wait_seconds:.1f}s ({attempt}/{max_retries})..."
            )
            time.sleep(wait_seconds)
        except HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else None
            if status_code not in retryable_status_codes or attempt == max_retries:
                raise ServiceMetricsFetchError(
                    f"Failed to fetch service metrics for {from_crs} -> {to_crs} on {date}: "
                    f"HTTP {status_code}",
                    status_code=status_code,
                    can_split=(status_code == 504),
                ) from exc
            wait_seconds = min(90, 10 * (2 ** (attempt - 1))) + random.uniform(0, 1)
            print(
                f"HTTP {status_code} for {from_crs} -> {to_crs} on {date}. "
                f"Retrying in {wait_seconds:.1f}s ({attempt}/{max_retries})..."
            )
            time.sleep(wait_seconds)


def build_daily_metrics_df(from_crs, to_crs, date, time_windows=time_windows):
    service_count_total = 0
    service_count_ontime = 0
    pending_windows = list(time_windows)

    while pending_windows:
        from_time, to_time = pending_windows.pop(0)
        print(
            f"  Window {from_time}-{to_time} for {from_crs} -> {to_crs} on {date}"
        )
        try:
            metrics_data = fetch_service_metrics(
                from_crs, to_crs, date, from_time, to_time
            )
        except ServiceMetricsFetchError as exc:
            split_windows = None
            if exc.can_split:
                split_windows = split_time_window(from_time, to_time)
            if split_windows:
                print(
                    f"  Splitting {from_time}-{to_time} into "
                    f"{split_windows[0][0]}-{split_windows[0][1]} and "
                    f"{split_windows[1][0]}-{split_windows[1][1]}"
                )
                pending_windows = split_windows + pending_windows
                continue
            raise

        services = metrics_data.get("Services", [])

        for service in services:
            attrs = service.get("serviceAttributesMetrics", {})
            service_count_total += int(attrs.get("matched_services", 0) or 0)

            # In HSP serviceMetrics responses, Metrics is a sibling of
            # serviceAttributesMetrics, not nested inside it.
            metrics = service.get("Metrics", [])
            if not metrics and isinstance(attrs.get("Metrics"), list):
                metrics = attrs.get("Metrics", [])
            if metrics:
                service_count_ontime += int(metrics[0].get("num_tolerance", 0) or 0)

    return pd.DataFrame(
        [
            {
                "date": date,
                "departure_rail_station_crs": from_crs,
                "destination_rail_station_crs": to_crs,
                "service_count_total": service_count_total,
                "service_count_ontime": service_count_ontime,
            }
        ]
    )

'''
   Fetches one full summary per route per date to build a full list of all service dates to process.
'''
def build_full_extract(routes=routes, date_start=date_start, date_end=date_end):   
    date_range = pd.date_range(start=date_start, end=date_end, freq="D")
    output_df = load_existing_output() #Load previously saved results
    failed_jobs = [] 
    unsaved_rows = 0 #Rows added since the last save
    completed_keys = {  #Already-completed (date, origin, destination) jobs, to prevent duplicates
        (
            row["date"],
            row["departure_rail_station_crs"],
            row["destination_rail_station_crs"],
        )
        for _, row in output_df.iterrows() # Loop over df row-by-row
    }

    for route in routes: # Iterate through every route in the range provided.
        for current_date in date_range: #Iterate through date range requested
            service_date = current_date.strftime("%Y-%m-%d") #Pandas timestamp to Y-m-d format string
            job_key = (service_date, route["from_crs"], route["to_crs"]) #Generate a key for each service
            
            print(job_key)

            if job_key in completed_keys: #Skip work that is present in the current output
                print(f"Skipping existing {route['from_crs']} -> {route['to_crs']} for {service_date}")
                continue
            print(f"Fetching {route['from_crs']} -> {route['to_crs']} for {service_date}")
            try:
                daily_df = build_daily_metrics_df( #Fetch daily service metrics for the route/date
                    from_crs=route["from_crs"],
                    to_crs=route["to_crs"],
                    date=service_date,
                )
            except ServiceMetricsFetchError as exc: #Save exception as exc if unable to fetch metrics
                failed_jobs.append(job_key) 
                print(f"Skipping {route['from_crs']} -> {route['to_crs']} for {service_date}: {exc}")
                continue
            
            #Append to output_df, mark job as complete
            output_df = pd.concat([output_df, daily_df], ignore_index=True) 
            completed_keys.add(job_key)
            unsaved_rows += len(daily_df)
            if unsaved_rows >= save_every_n_rows:
                save_output(output_df)
                unsaved_rows = 0

    if output_df.empty: #Run existing output if nothing was collected
        return load_existing_output()

    output_df = output_df.drop_duplicates( #Remove duplicate route/date rows 
        subset=["date", "departure_rail_station_crs", "destination_rail_station_crs"],
        keep="last", #Keep the most recent version
    ).reset_index(drop=True)
    
    # Save the final output and the list of failed jobs
    save_output(output_df)
    save_failed_jobs(failed_jobs)

    #Log failures
    if failed_jobs:
        print("Failed jobs:")
        for service_date, from_crs, to_crs in failed_jobs:
            print(f" - {from_crs} -> {to_crs} on {service_date}")
    return output_df

def main():
    df = build_full_extract() 
    print(df.head())
    print(df.shape)

if __name__ == "__main__":
    main()
