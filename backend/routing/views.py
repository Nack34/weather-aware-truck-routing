import logging

from rest_framework.decorators import api_view
from rest_framework.response import Response

from .services.geocoding import search_places
from .services.http import ProviderError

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

