from rest_framework import serializers


class OptimizeTripSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=255)
    destination = serializers.CharField(max_length=255)

    def validate_start(self, value):
        return value.strip()

    def validate_destination(self, value):
        return value.strip()
