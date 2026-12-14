import datetime
import json

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIRequestFactory, force_authenticate

import geno.tests.data as geno_testdata
from geno.api_views import ContractViewSet
from geno.models import Contract

from .base import GenoAdminTestCase


class ContractViewSetTest(GenoAdminTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        geno_testdata.create_contracts(cls)
        user_model = get_user_model()
        cls.user = user_model.objects.get(username="superuser")

    def test_subcontracts_are_excluded_in_api_view(self):
        Contract.objects.create(
            state="unterzeichnet", date=datetime.date(2020, 1, 1), main_contract=self.contracts[0]
        )
        factory = APIRequestFactory()
        view = ContractViewSet.as_view({"get": "list"})
        request = factory.get(reverse("contract-list"))
        force_authenticate(request, user=self.user)
        response = view(request)
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.render().content)
        self.assertEqual(data["count"], 1)
