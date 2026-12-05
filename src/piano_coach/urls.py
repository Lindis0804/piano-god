from django.urls import path

from . import views

urlpatterns = [
    path("docs", views.swagger_ui),
    path("hello", views.hello),
    path("health", views.health),
    path("midi/upload", views.upload),
    path("midi/upload/", views.upload),
    path("openapi.json", views.openapi_schema),
]
