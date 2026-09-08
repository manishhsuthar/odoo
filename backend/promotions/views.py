from rest_framework import generics

from accounts.permissions import IsAdminOrReadOnly

from .models import Coupon
from .serializers import CouponSerializer


class CouponListCreateView(generics.ListCreateAPIView):
    queryset = Coupon.objects.all()
    serializer_class = CouponSerializer
    # Cashiers need to look coupons up at the till; only admins may issue,
    # re-price or delete them.
    permission_classes = [IsAdminOrReadOnly]


class CouponDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Coupon.objects.all()
    serializer_class = CouponSerializer
    permission_classes = [IsAdminOrReadOnly]
