from django.urls import path
from rest_framework.routers import SimpleRouter
from . import views

from .saved import Saved
from .reader import reader, devices

router = SimpleRouter()
router.register("products", views.Products, basename="household-product")
router.register("tasks", views.Tasks, basename="household-task")
router.register("watchlist", views.Watchlist, basename="household-watch")
router.register("saved", Saved, basename="household-saved")
urlpatterns = [
    path("pulguita/",reader),
    path("reader-devices/",devices),
    path("checkout/", views.confirm_purchase),
    path("command/", views.command),
    path("telegram/", views.telegram_account),
    *router.urls,
]
