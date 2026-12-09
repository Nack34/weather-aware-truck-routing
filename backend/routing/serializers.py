from rest_framework import serializers

MAX_LOAD_LB = 120_000  # well above legal US gross limits; guards against typos


class PointSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-85, max_value=85)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, max_length=300)


class PlanRequestSerializer(serializers.Serializer):
    origin = PointSerializer()
    destination = PointSerializer()
    departure = serializers.DateTimeField(help_text="ISO 8601 with offset, e.g. 2026-12-08T14:00:00Z")
    load_lb = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LB)
    hos = serializers.BooleanField(default=True, help_text="Include Hours-of-Service breaks in ETAs")
    weather = serializers.JSONField(required=False, help_text="Forecasts fetched by the client (see 202 response)")

    def validate(self, attrs):
        o, d = attrs["origin"], attrs["destination"]
        if abs(o["lat"] - d["lat"]) < 1e-4 and abs(o["lon"] - d["lon"]) < 1e-4:
            raise serializers.ValidationError("Origin and destination must be different places.")
        return attrs


class HeatmapRequestSerializer(serializers.Serializer):
    corridor = serializers.ListField(
        child=serializers.ListField(child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
                                    min_length=2, max_length=2000),
        min_length=1,
        max_length=3,
    )
    departure = serializers.DateTimeField()
    load_lb = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LB)
    hours = serializers.IntegerField(min_value=1, max_value=48, default=48)
    offset_hours = serializers.IntegerField(min_value=0, max_value=24 * 15, default=0)
    weather = serializers.JSONField(required=False)
