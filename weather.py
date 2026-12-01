import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_CACHE_FILE = Path("weather_cache.json")
CACHE_TTL_SECONDS = 600
DEFAULT_TIMEOUT = 5
DEFAULT_RETRIES = 3
DEFAULT_BACKOFF = 1.0

WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


class WeatherError(Exception):
    pass


class CityNotFoundError(WeatherError):
    pass


class NetworkError(WeatherError):
    pass


def fetch_json(
    url: str,
    params: dict[str, Any],
    timeout: int = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    backoff: float = DEFAULT_BACKOFF,
) -> dict[str, Any]:
    last_error: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, params=params, timeout=timeout)
            response.raise_for_status()
            return response.json()
        except (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
        ) as exc:
            last_error = exc
        except requests.exceptions.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else 0
            if status_code >= 500:
                last_error = exc
            else:
                raise NetworkError(
                    f"Weather service returned an error (HTTP {status_code})."
                ) from exc
        except requests.exceptions.RequestException as exc:
            last_error = exc

        if attempt < retries and backoff > 0:
            time.sleep(backoff * attempt)

    raise NetworkError(
        "Could not connect to the weather service. Please check your internet connection and try again."
    ) from last_error


def load_cache(cache_file: Path = DEFAULT_CACHE_FILE) -> dict[str, Any]:
    if not cache_file.exists():
        return {}
    try:
        with cache_file.open("r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_cache(cache: dict[str, Any], cache_file: Path = DEFAULT_CACHE_FILE) -> None:
    try:
        with cache_file.open("w", encoding="utf-8") as file:
            json.dump(cache, file, indent=2)
    except OSError:
        pass


def get_cached_weather(
    city: str,
    cache_file: Path = DEFAULT_CACHE_FILE,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> dict[str, Any] | None:
    cache = load_cache(cache_file)
    entry = cache.get(city.strip().lower())
    if not entry:
        return None
    if time.time() - entry.get("timestamp", 0) < ttl_seconds:
        return entry["data"]
    return None


def cache_weather(
    city: str,
    weather_data: dict[str, Any],
    cache_file: Path = DEFAULT_CACHE_FILE,
) -> None:
    cache = load_cache(cache_file)
    cache[city.strip().lower()] = {
        "timestamp": time.time(),
        "data": weather_data,
    }
    save_cache(cache, cache_file)


def get_weather(
    city: str,
    cache_file: Path = DEFAULT_CACHE_FILE,
    timeout: int = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    backoff: float = DEFAULT_BACKOFF,
) -> tuple[dict[str, Any], bool]:
    cleaned_city = city.strip()
    if not cleaned_city:
        raise CityNotFoundError("Please provide a valid city name.")

    cached = get_cached_weather(cleaned_city, cache_file=cache_file)
    if cached is not None:
        return cached, True

    geo_data = fetch_json(
        GEOCODING_URL,
        params={"name": cleaned_city, "count": 1, "language": "en", "format": "json"},
        timeout=timeout,
        retries=retries,
        backoff=backoff,
    )

    results = geo_data.get("results")
    if not results:
        raise CityNotFoundError(
            f"City '{cleaned_city}' not found. Please check the spelling and try again."
        )

    location = results[0]
    weather_json = fetch_json(
        WEATHER_URL,
        params={
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
        },
        timeout=timeout,
        retries=retries,
        backoff=backoff,
    )

    current = weather_json.get("current", {})
    code = current.get("weather_code")
    weather_data = {
        "city": location.get("name", cleaned_city),
        "country": location.get("country", ""),
        "temperature_c": current.get("temperature_2m"),
        "feels_like_c": current.get("apparent_temperature"),
        "humidity_pct": current.get("relative_humidity_2m"),
        "wind_kmh": current.get("wind_speed_10m"),
        "condition": WEATHER_CODES.get(code, f"Unknown (code {code})"),
    }

    cache_weather(cleaned_city, weather_data, cache_file=cache_file)
    return weather_data, False


def format_weather(data: dict[str, Any], from_cache: bool) -> str:
    location_label = (
        f"{data['city']}, {data['country']}" if data["country"] else data["city"]
    )
    source_label = "cached (valid for 10 min)" if from_cache else "live"
    return (
        f"Weather for {location_label} [{source_label}]\n"
        f"  Condition:   {data['condition']}\n"
        f"  Temperature: {data['temperature_c']}°C (feels like {data['feels_like_c']}°C)\n"
        f"  Humidity:    {data['humidity_pct']}%\n"
        f"  Wind Speed:  {data['wind_kmh']} km/h"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch current weather for a city.")
    parser.add_argument(
        "city", nargs="+", help="Name of the city (e.g., Islamabad or New York)"
    )
    args = parser.parse_args(argv)
    city_name = " ".join(args.city)

    try:
        weather_data, from_cache = get_weather(city_name)
    except (CityNotFoundError, NetworkError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(format_weather(weather_data, from_cache))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
