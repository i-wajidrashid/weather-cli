# weather-cli

A command-line tool that fetches the current weather for any city using the Open-Meteo API.

## Features

- Fetch current temperature, feels-like temperature, humidity, wind speed, and sky condition from the terminal
- Request timeout (5 seconds) with automatic retries (up to 3 attempts) on network errors or timeouts
- Clear error messages for unknown cities and missing internet connections
- 10-minute local file cache (`weather_cache.json`) to avoid unnecessary repeat API calls
- Automated test suite using a mocked network (`pytest`)

## Setup

```bash
git clone git@github.com:i-wajidrashid/weather-cli.git
cd weather-cli
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt# weather-cli
