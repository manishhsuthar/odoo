from rest_framework import generics

from accounts.permissions import IsCashierOrAdmin

from .models import Payment
from .serializers import PaymentSerializer


class PaymentListCreateView(generics.ListCreateAPIView):
    # Payment records are financial history: only staff who handle money may
    # read or record them. This was IsAuthenticated, so kitchen accounts could
    # list every payment and post new ones.
    queryset = Payment.objects.select_related("order", "processed_by")
    serializer_class = PaymentSerializer
    permission_classes = [IsCashierOrAdmin]

    def perform_create(self, serializer):
        serializer.save(processed_by=self.request.user)


class PaymentDetailView(generics.RetrieveAPIView):
    queryset = Payment.objects.select_related("order", "processed_by")
    serializer_class = PaymentSerializer
    permission_classes = [IsCashierOrAdmin]
