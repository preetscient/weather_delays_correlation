# weather_delays_correlation

- Before running set environment variables with your username and password for National Rail and for CEDA.
- conda env create -f environment.yml to install required packages
- Load and run the pipeline in bash with: source run_pipeline.sh

There are three scripts to run in order to create the weather-delay dataset:
1. ingest_ceda_rainfall.py
2. ingest_HSP_delays.py
3. combine_tables.py

| File | Purpose | Produced From | Key Contents |
|---|---|---|---|
| `rainfall.csv` | Raw weather input data | Created by the rainfall ingestion step | Hourly rainfall observations, including `ob_end_time`, `prcp_amt`, and `weather_station` |
| `HSP_output.csv` | Raw rail extract from the HSP API | Created by the HSP ingestion script | Daily route-level rail metrics: `date`, `departure_rail_station_crs`, `destination_rail_station_crs`, `service_count_total`, `service_count_ontime` |
| `weather_daily.csv` | Aggregated daily weather table | Built from `rainfall.csv` in `combine_tables.py` | Night-before rainfall totals by `date` and `weather_station`, stored as `rainfall_nightbefore_mm` |
| `rail_daily.csv` | Cleaned daily rail table | Built from `HSP_output.csv` in `combine_tables.py` | One row per `date` and route, with `service_count_total` and `service_count_ontime` |
| `weather_rail_output.csv` | Final merged analysis dataset | Built by joining `weather_daily.csv` and `rail_daily.csv` | Combined rail and weather data for each route-day, including rainfall, route, and service performance metrics |
