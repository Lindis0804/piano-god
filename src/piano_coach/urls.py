from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
    path("midi/upload", views.upload),
    path("midi/upload/", views.upload),
]
