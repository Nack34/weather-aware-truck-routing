from django.apps import AppConfig


class RoutingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "routing"
    verbose_name = "Weather-aware truck routing"

    def ready(self):
        import os

        if os.environ.get("DEMO_MODE", "").lower() in {"1", "true", "yes"}:
            from . import demo

            demo.install()
