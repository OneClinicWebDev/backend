from django.contrib import admin
from django.http import JsonResponse
from django.urls import path, include
from core.api.views_auth import TokenProtegidoView
from rest_framework_simplejwt.views import (
    TokenRefreshView,
    TokenBlacklistView,
)


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    path("api/", include("core.api.urls")),
    path("api/", include("gestao.urls")),
    path("api/token/", TokenProtegidoView.as_view(), name="login"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("api/token/blacklist/", TokenBlacklistView.as_view(), name="logout"),
]