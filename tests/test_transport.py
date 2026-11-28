"""Unit tests for transport tool"""

from unittest.mock import Mock, patch

import requests

from src.tools.transport import (
    TransportInput,
    TransportTool,
    _parse_coordinates,
    get_transport_info,
)


class TestParseCoordinates:
    """Tests for coordinate string parsing."""

    def test_valid_coordinates(self):
        assert _parse_coordinates("25.03,121.56") == (25.03, 121.56)
        assert _parse_coordinates("22.75, 121.15") == (22.75, 121.15)

    def test_invalid_coordinates(self):
        assert _parse_coordinates("台北") is None
        assert _parse_coordinates("25.03") is None
        assert _parse_coordinates("abc,def") is None
        assert _parse_coordinates("") is None


class TestTransportTool:
    """Tests for the TransportTool."""

    def test_invalid_input_empty_origin(self):
        tool = TransportTool()
        result = tool(TransportInput(origin="", destination="台北"))
        assert result.success is False
        assert result.error.type == "invalid_input"

    def test_invalid_input_empty_destination(self):
        tool = TransportTool()
        result = tool(TransportInput(origin="台北", destination=""))
        assert result.success is False
        assert result.error.type == "invalid_input"

    def test_invalid_mode(self):
        tool = TransportTool()
        result = tool(TransportInput(origin="台北", destination="台東", mode="flying"))
        assert result.success is False
        assert result.error.type == "invalid_input"

    @patch("src.tools.transport.requests.Session.get")
    def test_origin_not_found(self, mock_get):
        mock_response = Mock()
        mock_response.json.return_value = []
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        tool = TransportTool()
        result = tool(TransportInput(origin="不存在的地方xx", destination="台北"))
        assert result.success is False
        assert result.error.type == "origin_not_found"

    @patch("src.tools.transport.requests.Session.get")
    def test_successful_route(self, mock_get):
        # "卑南" is not in LOCAL_CITY_COORDS so it goes through Nominatim (mocked).
        # "台東" resolves via LOCAL_CITY_COORDS (no external call).
        # Then one OSRM route call.
        geocode_response = Mock()
        geocode_response.json.return_value = [{"lat": "22.75", "lon": "121.15"}]
        geocode_response.raise_for_status.return_value = None

        route_response = Mock()
        route_response.json.return_value = {
            "routes": [{"distance": 350000, "duration": 18000}]
        }
        route_response.raise_for_status.return_value = None

        mock_get.side_effect = [geocode_response, route_response]

        tool = TransportTool()
        result = tool(TransportInput(origin="卑南", destination="台東", mode="driving"))
        assert result.success is True
        assert result.data.origin == "卑南"
        assert result.data.destination == "台東"
        assert result.data.mode == "driving"
        assert result.data.distance_meters == 350000
        assert result.data.distance_km == 350.0
        assert result.data.duration_seconds == 18000
        assert result.data.duration_min == 300.0
        assert result.data.source == "osrm"

    @patch("src.tools.transport.requests.Session.get")
    def test_route_timeout(self, mock_get):
        geocode_response = Mock()
        geocode_response.json.return_value = [{"lat": "22.75", "lon": "121.15"}]
        geocode_response.raise_for_status.return_value = None

        mock_get.side_effect = [
            geocode_response,
            requests.exceptions.Timeout(),
        ]

        tool = TransportTool()
        result = tool(TransportInput(origin="卑南", destination="台東"))
        assert result.success is False
        assert result.error.type == "timeout"

    @patch("src.tools.transport.requests.Session.get")
    def test_coordinate_input(self, mock_get):
        """Passing 'lat,lon' strings should skip geocoding and go straight to routing."""
        route_response = Mock()
        route_response.json.return_value = {
            "routes": [{"distance": 10000, "duration": 600}]
        }
        route_response.raise_for_status.return_value = None

        # Only one call expected: the OSRM route (no geocoding for coordinates)
        mock_get.return_value = route_response

        tool = TransportTool()
        result = tool(
            TransportInput(origin="25.03,121.56", destination="22.75,121.15", mode="driving")
        )
        assert result.success is True
        assert result.data.distance_meters == 10000
        assert result.data.distance_km == 10.0


class TestGetTransportInfo:
    """Tests for the backward-compatible convenience function."""

    @patch("src.tools.transport.requests.Session.get")
    def test_success(self, mock_get):
        route_response = Mock()
        route_response.json.return_value = {
            "routes": [{"distance": 5000, "duration": 300}]
        }
        route_response.raise_for_status.return_value = None

        mock_get.return_value = route_response

        result = get_transport_info("台北", "新北", mode="driving")
        assert result["success"] is True
        assert result["distance_km"] == 5.0
        assert result["duration_min"] == 5.0
        assert result["source"] == "osrm"

    @patch("src.tools.transport.requests.Session.get")
    def test_failure(self, mock_get):
        mock_response = Mock()
        mock_response.json.return_value = []
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        result = get_transport_info("不存在的地方", "台北")
        assert result["success"] is False
        assert "error_type" in result
        assert "message" in result
