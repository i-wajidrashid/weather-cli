import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

import weather


def make_mock_response(payload: dict, status_code: int = 200) -> MagicMock:
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = payload
    if status_code >= 400:
        http_error = requests.exceptions.HTTPError(response=response)
        response.raise_for_status.side_effect = http_error
    else:
        response.raise_for_status.return_value = None
    return response


FAKE_GEO_RESPONSE = {
    "results": [
        {
            "name": "Islamabad",
            "country": "Pakistan",
            "latitude": 33.7215,
            "longitude": 73.0433,
        }
    ]
}

FAKE_WEATHER_RESPONSE = {
    "current": {
        "temperature_2m": 22.5,
        "apparent_temperature": 21.8,
        "relative_humidity_2m": 45,
        "wind_speed_10m": 10.2,
        "weather_code": 0,
    }
}


def test_get_weather_success(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"

    with patch("weather.requests.get") as mock_get:
        mock_get.side_effect = [
            make_mock_response(FAKE_GEO_RESPONSE),
            make_mock_response(FAKE_WEATHER_RESPONSE),
        ]

        data, from_cache = weather.get_weather(
            "Islamabad", cache_file=cache_file, backoff=0
        )

    assert from_cache is False
    assert data["city"] == "Islamabad"
    assert data["country"] == "Pakistan"
    assert data["temperature_c"] == 22.5
    assert data["condition"] == "Clear sky"
    assert mock_get.call_count == 2


def test_wrong_city_raises_city_not_found(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"

    with patch("weather.requests.get") as mock_get:
        mock_get.return_value = make_mock_response({"generationtime_ms": 0.5})

        with pytest.raises(weather.CityNotFoundError, match="not found"):
            weather.get_weather("FakeCityXYZ", cache_file=cache_file, backoff=0)

    assert mock_get.call_count == 1


def test_no_internet_retries_and_raises_network_error(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"

    with patch(
        "weather.requests.get",
        side_effect=requests.exceptions.ConnectionError("No internet"),
    ) as mock_get:
        with pytest.raises(weather.NetworkError, match="check your internet connection"):
            weather.get_weather(
                "Islamabad", cache_file=cache_file, retries=3, backoff=0
            )

    assert mock_get.call_count == 3


def test_timeout_retries_and_succeeds(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"

    with patch("weather.requests.get") as mock_get:
        mock_get.side_effect = [
            requests.exceptions.Timeout("Request timed out"),
            make_mock_response(FAKE_GEO_RESPONSE),
            make_mock_response(FAKE_WEATHER_RESPONSE),
        ]

        data, from_cache = weather.get_weather(
            "Islamabad", cache_file=cache_file, retries=3, backoff=0
        )

    assert from_cache is False
    assert data["city"] == "Islamabad"
    assert mock_get.call_count == 3


def test_cache_prevents_repeat_network_calls(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"

    with patch("weather.requests.get") as mock_get:
        mock_get.side_effect = [
            make_mock_response(FAKE_GEO_RESPONSE),
            make_mock_response(FAKE_WEATHER_RESPONSE),
        ]

        first_data, first_cached = weather.get_weather(
            "Islamabad", cache_file=cache_file, backoff=0
        )
        second_data, second_cached = weather.get_weather(
            "islamabad", cache_file=cache_file, backoff=0
        )

    assert first_cached is False
    assert second_cached is True
    assert first_data == second_data
    assert mock_get.call_count == 2


def test_expired_cache_makes_fresh_network_call(tmp_path: Path) -> None:
    cache_file = tmp_path / "cache.json"
    expired_entry = {
        "islamabad": {
            "timestamp": time.time() - 601,
            "data": {"city": "Islamabad", "country": "Pakistan", "temperature_c": 10.0},
        }
    }
    cache_file.write_text(json.dumps(expired_entry), encoding="utf-8")

    with patch("weather.requests.get") as mock_get:
        mock_get.side_effect = [
            make_mock_response(FAKE_GEO_RESPONSE),
            make_mock_response(FAKE_WEATHER_RESPONSE),
        ]

        data, from_cache = weather.get_weather(
            "Islamabad", cache_file=cache_file, backoff=0
        )

    assert from_cache is False
    assert data["temperature_c"] == 22.5
    assert mock_get.call_count == 2


def test_cli_wrong_city_prints_clear_error(capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "weather.get_weather",
        side_effect=weather.CityNotFoundError("City 'Nope' not found."),
    ):
        exit_code = weather.main(["Nope"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "City 'Nope' not found." in captured.err


def test_cli_no_internet_prints_clear_error(capsys: pytest.CaptureFixture[str]) -> None:
    with patch(
        "weather.get_weather",
        side_effect=weather.NetworkError("Please check your internet connection."),
    ):
        exit_code = weather.main(["Islamabad"])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "check your internet connection" in captured.err
