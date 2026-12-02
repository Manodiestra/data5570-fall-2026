from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from . import chat, storage
from .models import Calendar, ChatMessage, Event, User
from .serializers import (
    CalendarSerializer,
    ChatMessageSerializer,
    ChatRequestSerializer,
    EventImageSerializer,
    EventSerializer,
    UserSerializer,
)

# Every view requires an authenticated user (DEFAULT_PERMISSION_CLASSES in
# settings.py) and only exposes that user's own data. Other users' objects
# 404 rather than 403, so their existence isn't revealed.


class UserViewSet(viewsets.ModelViewSet):
    """The signed-in user's own profile. Accounts are created and deleted
    through Supabase Auth, so there's no create or delete here."""

    serializer_class = UserSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return User.objects.filter(pk=self.request.user.pk)

    @action(detail=False, methods=["get", "patch"])
    def me(self, request):
        if request.method == "GET":
            return Response(self.get_serializer(request.user).data)
        serializer = self.get_serializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class CalendarViewSet(viewsets.ModelViewSet):
    serializer_class = CalendarSerializer

    def get_queryset(self):
        return Calendar.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)


class EventViewSet(viewsets.ModelViewSet):
    serializer_class = EventSerializer

    def get_queryset(self):
        return Event.objects.filter(calendar__owner=self.request.user)

    def perform_create(self, serializer):
        serializer.save(organizer=self.request.user)

    def perform_destroy(self, instance):
        path = instance.image_path
        instance.delete()
        if path:
            storage.delete(path)

    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser, FormParser])
    def image(self, request, pk=None):
        """POST (multipart, field `image`) sets the event's picture, replacing
        any existing one. DELETE removes it. Returns the updated event."""
        event = self.get_object()  # 404s for other users' events
        old_path = event.image_path

        if request.method == "POST":
            serializer = EventImageSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            try:
                event.image_path = storage.upload(
                    f"{request.user.pk}/{event.pk}", serializer.validated_data["image"]
                )
            except storage.StorageError as error:
                return Response({"detail": str(error)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        else:
            event.image_path = None

        event.save(update_fields=["image_path", "updated_at"])
        if old_path:
            storage.delete(old_path)
        return Response(self.get_serializer(event).data)


class ChatView(APIView):
    """The signed-in user's conversation with the AI assistant.

    GET    -> the conversation so far, oldest first.
    POST   {"message": "...", "timezone": "America/Denver"}
           -> {"user_message": {...}, "reply": {...}}; both are saved.
    DELETE -> clears the conversation.
    """

    def get(self, request):
        messages = ChatMessage.objects.filter(user=request.user)
        return Response(ChatMessageSerializer(messages, many=True).data)

    def post(self, request):
        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        message = serializer.validated_data["message"]
        tz = chat.resolve_timezone(serializer.validated_data.get("timezone"), request.user.timezone)

        # Most recent turns, oldest first, starting on a user turn.
        history = list(
            ChatMessage.objects.filter(user=request.user).order_by("-created_at", "-id")[
                : chat.HISTORY_LIMIT
            ]
        )[::-1]
        while history and history[0].role != ChatMessage.Role.USER:
            history.pop(0)

        try:
            reply = chat.run_chat(request.user, message, history, tz)
        except chat.ChatError as error:
            return Response({"detail": error.message}, status=error.status)

        # Save only after a successful reply, so a failed request doesn't leave
        # an unanswered message in the history.
        with transaction.atomic():
            user_message = ChatMessage.objects.create(
                user=request.user, role=ChatMessage.Role.USER, content=message
            )
            reply_message = ChatMessage.objects.create(
                user=request.user, role=ChatMessage.Role.MODEL, content=reply
            )
        return Response(
            {
                "user_message": ChatMessageSerializer(user_message).data,
                "reply": ChatMessageSerializer(reply_message).data,
            },
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request):
        ChatMessage.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
