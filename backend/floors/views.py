import re

from rest_framework import generics

from accounts.permissions import IsAdminOrReadOnly, IsAdminRole, IsCashierOrAdmin

from .models import Floor, Table
from .serializers import FloorSerializer, TableSerializer


def natural_sort_key(name):
    return [int(text) if text.isdigit() else text.lower()
            for text in re.split(r"(\d+)", name or "")]


class FloorListCreateView(generics.ListCreateAPIView):
    queryset = Floor.objects.filter(is_active=True)
    serializer_class = FloorSerializer
    permission_classes = [IsAdminOrReadOnly]


class FloorDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Floor.objects.all()
    serializer_class = FloorSerializer
    permission_classes = [IsAdminOrReadOnly]


class TableListCreateView(generics.ListCreateAPIView):
    serializer_class = TableSerializer
    permission_classes = [IsAdminOrReadOnly]

    def get_queryset(self):
        # Natural ordering ("f2" before "f10") cannot be expressed in SQL here,
        # so sort in Python -- but only after select_related, or the serializer
        # queries the floor once per table.
        tables = list(Table.objects.select_related("floor"))
        tables.sort(key=lambda t: (t.floor_id or 0, natural_sort_key(t.name)))
        return tables


class TableDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Table.objects.select_related("floor")
    serializer_class = TableSerializer

    def get_permissions(self):
        # Cashiers seat and clear tables, so they need PATCH/PUT. Creating and
        # removing tables is a floor-plan change, which stays with admins.
        if self.request.method == "DELETE":
            return [IsAdminRole()]
        if self.request.method in ("PUT", "PATCH"):
            return [IsCashierOrAdmin()]
        return [IsAdminOrReadOnly()]
