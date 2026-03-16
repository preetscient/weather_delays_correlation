#!/bin/zsh

# Load with: source run_pipeline.sh

python ingest_ceda_rainfall.py
python ingest_HSP_delays.py
python combine_tables.py
