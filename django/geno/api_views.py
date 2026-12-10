import logging

from django.contrib.auth.models import Group, User
from rest_framework import permissions, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from credit_accounting.api_views import get_capabilities as credit_accounting_capabilities
from geno.models import Contract, RentalUnit
from geno.serializers import (
    ContractSerializer,
    GroupSerializer,
    RentalUnitSerializer,
    UserSerializer,
)
from reservation.api_views import get_capabilities as reservation_capabilities

logger = logging.getLogger("geno")


class UserViewSet(viewsets.ModelViewSet):
    """
    API endpoint that allows users to be viewed or edited.
    """

    queryset = User.objects.all().order_by("-date_joined")
    serializer_class = UserSerializer
    # permission_classes = [permissions.IsAuthenticated]


class GroupViewSet(viewsets.ModelViewSet):
    """
    API endpoint that allows groups to be viewed or edited.
    """

    queryset = Group.objects.all()
    serializer_class = GroupSerializer
    # permission_classes = [permissions.IsAuthenticated]


class RentalUnitViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint that allows active rental units to be viewed.
    """

    queryset = RentalUnit.objects.filter(active=True)
    serializer_class = RentalUnitSerializer
    # permission_classes = [permissions.IsAuthenticated]


class ContractViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint that allows active contracts to be viewed (excluding subcontracts).
    """

    queryset = Contract.objects.filter(state__in=("unterzeichnet", "gekuendigt")).filter(
        main_contract=None
    )
    serializer_class = ContractSerializer
    # permission_classes = [permissions.IsAuthenticated]


def get_capabilities(request, capabilities):
    capabilities["features"] = []
    if hasattr(request.user, "address"):
        roles = request.user.address.get_roles()
        if "user" in roles:
            capabilities["features"].append("calendar")
            capabilities["features"].append("reservation")
        if "member" in roles or "renter" in roles:
            capabilities["features"].append("chat")
            capabilities["features"].append("cloud")
        if "renter" in roles:
            capabilities["features"].append("report")
            capabilities["features"].append("docs")
            capabilities["features"].append("energy-monitoring")
        if "community" in roles or "renter" in roles:
            capabilities["features"].append("chat_community")
    return


class CapabilitiesView(APIView):
    """
    Get capabilities/permissions for user.
    """

    permission_classes = [permissions.AllowAny]
    # permission_classes = [permissions.IsAuthenticated] ## Only admins

    def get(self, request, format=None):
        capabilities = {}
        get_capabilities(request, capabilities)
        reservation_capabilities(request, capabilities)
        credit_accounting_capabilities(request, capabilities)
        return Response({"status": "OK", "capabilities": capabilities})
