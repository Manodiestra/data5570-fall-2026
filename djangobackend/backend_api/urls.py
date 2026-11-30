from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import CalendarViewSet, ChatView, EventViewSet, UserViewSet

router = DefaultRouter()
router.register("users", UserViewSet, basename="user")
router.register("calendars", CalendarViewSet, basename="calendar")
router.register("events", EventViewSet, basename="event")

urlpatterns = router.urls + [
    path("chat/", ChatView.as_view(), name="chat"),
]
