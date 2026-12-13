from django.urls import path

from trips.views import OptimizeTripView


urlpatterns = [
    path(
        "optimize/",
        OptimizeTripView.as_view(),
        name="optimize-trip",
    ),
]
