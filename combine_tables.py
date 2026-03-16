import pandas as pd


RAW_RAINFALL_PATH = "rainfall.csv"
WEATHER_OUTPUT_PATH = "weather_daily.csv"
RAW_RAIL_PATH = "HSP_output.csv"
RAIL_OUTPUT_PATH = "rail_daily.csv"
FINAL_OUTPUT_PATH = "weather_rail_output.csv"
HOURLY_DOMAIN = "AWSHRLY"
HOURLY_COUNT = 1
NIGHT_HOURS = {18, 19, 20, 21, 22, 23}
ROUTE_TO_WEATHER_STATION = {
    ("KGX", "LDS"): "bramham",
    ("LDS", "BDQ"): "bradford",
}
REQUIRED_RAINFALL_COLUMNS = {
    "ob_end_time",
    "prcp_amt",
    "met_domain_name",
    "ob_hour_count",
    "weather_station",
}
REQUIRED_RAIL_COLUMNS = {
    "date",
    "departure_rail_station_crs",
    "destination_rail_station_crs",
}


def load_rainfall_data(path=RAW_RAINFALL_PATH):
    df = pd.read_csv(path)

    if "Unnamed: 0" in df.columns:
        df = df.drop(columns=["Unnamed: 0"])

    missing_columns = REQUIRED_RAINFALL_COLUMNS.difference(df.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"rainfall input is missing required columns: {missing}")

    df["ob_end_time"] = pd.to_datetime(df["ob_end_time"], errors="coerce")
    df["prcp_amt"] = pd.to_numeric(df["prcp_amt"], errors="coerce").fillna(0.0)
    df["ob_hour_count"] = pd.to_numeric(df["ob_hour_count"], errors="coerce")
    df["weather_station"] = (
        df["weather_station"].astype("string").str.strip().str.lower()
    )

    return df


def build_weather_daily_table(df, rail_daily_df):
    required_weather_stations = set(ROUTE_TO_WEATHER_STATION.values())
    if rail_daily_df.empty:
        return pd.DataFrame(columns=["date", "weather_station", "rainfall_nightbefore_mm"])

    rail_dates = pd.to_datetime(rail_daily_df["date"], errors="coerce").dropna()
    if rail_dates.empty:
        return pd.DataFrame(columns=["date", "weather_station", "rainfall_nightbefore_mm"])

    date_start = rail_dates.min().normalize()
    date_end = rail_dates.max().normalize()

    df = df.loc[
        df["met_domain_name"].eq(HOURLY_DOMAIN)
        & df["ob_hour_count"].eq(HOURLY_COUNT)
        & df["ob_end_time"].notna()
        & df["weather_station"].isin(required_weather_stations)
    ].copy()

    df["service_date"] = df["ob_end_time"].dt.normalize() + pd.Timedelta(days=1)
    df["hour"] = df["ob_end_time"].dt.hour

    df = df.loc[
        df["hour"].isin(NIGHT_HOURS)
        & df["service_date"].between(date_start, date_end)
    ].copy()

    weather_daily = (
        df.groupby(["service_date", "weather_station"], as_index=False)["prcp_amt"]
        .sum()
        .rename(
            columns={
                "service_date": "date",
                "prcp_amt": "rainfall_nightbefore_mm",
            }
        )
    )

    all_dates = pd.date_range(date_start, date_end, freq="D").date
    full_index = pd.MultiIndex.from_product(
        [all_dates, sorted(required_weather_stations)],
        names=["date", "weather_station"],
    )

    weather_daily["date"] = weather_daily["date"].dt.date
    weather_daily["rainfall_nightbefore_mm"] = weather_daily["rainfall_nightbefore_mm"].round(3)
    weather_daily = (
        weather_daily.set_index(["date", "weather_station"])
        .reindex(full_index, fill_value=0.0)
        .reset_index()
    )

    return weather_daily.sort_values(["date", "weather_station"]).reset_index(drop=True)


def load_rail_data(path=RAW_RAIL_PATH):
    df = pd.read_csv(path)

    if "Unnamed: 0" in df.columns:
        df = df.drop(columns=["Unnamed: 0"])

    missing_columns = REQUIRED_RAIL_COLUMNS.difference(df.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"rail input is missing required columns: {missing}")

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    if "service_count_total" in df.columns:
        df["service_count_total"] = pd.to_numeric(df["service_count_total"], errors="coerce").fillna(0).astype(int)
    if "service_count_ontime" in df.columns:
        df["service_count_ontime"] = pd.to_numeric(df["service_count_ontime"], errors="coerce").fillna(0).astype(int)

    return df


def build_rail_daily_table(df):
    df = df.loc[df["date"].notna()].copy()
    if {"service_count_total", "service_count_ontime"}.issubset(df.columns):
        rail_daily = df.loc[
            :,
            [
                "date",
                "departure_rail_station_crs",
                "destination_rail_station_crs",
                "service_count_total",
                "service_count_ontime",
            ],
        ].copy()
        rail_daily["date"] = rail_daily["date"].dt.date
    else:
        df["date"] = df["date"].dt.date
        df["on_time"] = df["on_time"].astype("boolean").fillna(False)
        rail_daily = (
            df.groupby(
                ["date", "departure_rail_station_crs", "destination_rail_station_crs"],
                as_index=False,
            )
            .agg(
                service_count_total=("rid", "nunique"),
                service_count_ontime=("on_time", "sum"),
            )
        )
        rail_daily["service_count_total"] = rail_daily["service_count_total"].astype(int)
        rail_daily["service_count_ontime"] = rail_daily["service_count_ontime"].astype(int)

    return rail_daily.sort_values(
        ["date", "departure_rail_station_crs", "destination_rail_station_crs"]
    ).reset_index(drop=True)


def attach_weather_station(rail_daily_df):
    rail_daily_df = rail_daily_df.copy()
    rail_daily_df["weather_station"] = list(
        zip(
            rail_daily_df["departure_rail_station_crs"],
            rail_daily_df["destination_rail_station_crs"],
        )
    )
    rail_daily_df["weather_station"] = rail_daily_df["weather_station"].map(ROUTE_TO_WEATHER_STATION)
    return rail_daily_df.loc[rail_daily_df["weather_station"].notna()].copy()


def build_final_output(weather_daily_df, rail_daily_df):
    rail_daily_with_station = attach_weather_station(rail_daily_df)

    final_df = rail_daily_with_station.merge(
        weather_daily_df,
        on=["date", "weather_station"],
        how="left",
    )

    final_df["rainfall_nightbefore_mm"] = final_df["rainfall_nightbefore_mm"].fillna(0.0)

    final_columns = [
        "date",
        "departure_rail_station_crs",
        "destination_rail_station_crs",
        "weather_station",
        "rainfall_nightbefore_mm",
        "service_count_total",
        "service_count_ontime",
    ]

    return final_df.loc[:, final_columns].sort_values(
        ["date", "departure_rail_station_crs", "destination_rail_station_crs"]
    ).reset_index(drop=True)


def main():
    rail_df = load_rail_data()
    rail_daily_df = build_rail_daily_table(rail_df)
    rainfall_df = load_rainfall_data()
    weather_daily_df = build_weather_daily_table(rainfall_df, rail_daily_df)
    final_df = build_final_output(weather_daily_df, rail_daily_df)

    weather_daily_df.to_csv(WEATHER_OUTPUT_PATH, index=False)
    rail_daily_df.to_csv(RAIL_OUTPUT_PATH, index=False)
    final_df.to_csv(FINAL_OUTPUT_PATH, index=False)

    print(weather_daily_df.head())
    print(weather_daily_df.shape)
    print(rail_daily_df.head())
    print(rail_daily_df.shape)
    print(final_df.head())
    print(final_df.shape)


if __name__ == "__main__":
    main()
