from django.urls import include, path, re_path

from routing.views import spa_index

urlpatterns = [
    path("api/", include("routing.urls")),
    # Any other path is a client-side route of the React SPA. Real files under
    # frontend/dist (index.html, /assets/*) are served earlier by WhiteNoise.
    re_path(r"^(?!api/).*$", spa_index, name="spa"),
]
