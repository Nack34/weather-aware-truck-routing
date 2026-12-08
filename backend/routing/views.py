import logging

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import HeatmapRequestSerializer, PlanRequestSerializer
from .services.geocoding import search_places
from .services.heatmap import build_heatmap
from .services.http import ProviderError
from .services.planner import plan_trip

log = logging.getLogger(__name__)


def _provider_error(exc: ProviderError) -> Response:
    return Response({"error": exc.message, "provider": exc.provider}, status=exc.status)


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode(request):
    query = request.query_params.get("q", "").strip()
    if len(query) < 2:
        return Response({"results": []})
    try:
        return Response({"results": search_places(query[:200])})
    except ProviderError as exc:
        return _provider_error(exc)


@api_view(["POST"])
def plan(request):
    ser = PlanRequestSerializer(data=request.data)
    if not ser.is_valid():
        return Response({"error": "Invalid request", "details": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
    data = ser.validated_data
    try:
        result = plan_trip(
            (data["origin"]["lat"], data["origin"]["lon"]),
            (data["destination"]["lat"], data["destination"]["lon"]),
            data["departure"],
            data["load_lb"],
            hos=data["hos"],
        )
    except ProviderError as exc:
        return _provider_error(exc)
    return Response(result)


@api_view(["POST"])
def heatmap(request):
    ser = HeatmapRequestSerializer(data=request.data)
    if not ser.is_valid():
        return Response({"error": "Invalid request", "details": ser.errors}, status=status.HTTP_400_BAD_REQUEST)
    data = ser.validated_data
    corridors = [[(p[0], p[1]) for p in line] for line in data["corridor"]]
    try:
        result = build_heatmap(corridors, data["departure"], data["load_lb"], data["hours"])
    except ProviderError as exc:
        return _provider_error(exc)
    return Response(result)

