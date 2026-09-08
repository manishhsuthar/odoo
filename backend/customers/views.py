from rest_framework import generics

from accounts.permissions import IsAdminRole, IsCashierOrAdmin

from .models import Customer
from .serializers import CustomerSerializer


class CustomerListCreateView(generics.ListCreateAPIView):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
    # Customer records hold names, emails and phone numbers. Kitchen staff have
    # no reason to read or write them.
    permission_classes = [IsCashierOrAdmin]


class CustomerDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
    permission_classes = [IsCashierOrAdmin]

    def get_permissions(self):
        if self.request.method == "DELETE":
            return [IsAdminRole()]
        return super().get_permissions()
