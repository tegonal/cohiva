import datetime
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.http import HttpResponse
from django.test import tag

from geno.documents import get_context_data
from geno.forms import MemberMailActionForm
from geno.models import (
    Address,
    ContentTemplate,
    Document,
    DocumentType,
    GenericAttribute,
    Invoice,
    InvoiceCategory,
    Member,
    MemberAttribute,
    MemberAttributeType,
    Share,
)
from geno.tests import data as geno_testdata
from geno.utils import fill_pod_template, odt2pdf

from .base import (
    DocumentCreationMockMixin,
    GenoAdminTestCase,
    fill_template_effect,
    odt2pdf_effect,
)


class DocumentSendTest(DocumentCreationMockMixin, GenoAdminTestCase):
    # Specify correct import paths for patching
    patch_target_fill_template = "geno.documents.fill_pod_template"
    patch_target_odt2pdf = "geno.documents.odt2pdf"

    def test_select_without_session(self):
        response = self.client.get("/geno/member/send_mail/select/")
        self.assertRedirects(response, "/geno/member/send_mail/")

    def form_filter_active_members(self):
        response = self.client.get("/geno/member/send_mail/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Basis-Datensatz", response.content.decode())

        post_data = {
            "base_dataset": "active_members",
            "select_attributeA_value": "--OHNE--",
            "select_attributeB_value": "--OHNE--",
            "select_flag_01": "none",
            "select_flag_02": "none",
            "select_flag_03": "none",
            "select_flag_04": "none",
            "select_flag_05": "none",
            "filter_invoice": "none",
            "filter_invoice_consolidated": "none",
        }
        response = self.client.post("/geno/member/send_mail/", post_data)
        self.assertRedirects(
            response, "/geno/member/send_mail/select/", fetch_redirect_response=False
        )

    def form_select_members(self):
        response = self.client.get("/geno/member/send_mail/select/")
        self.assertEqual(response.status_code, 200)
        self.assertInHTML("Muster, Hans", response.content.decode())

        post_data = {
            "select_members": [
                self.members[0].pk,
                self.members[1].pk,
                self.members[2].pk,
                self.members[3].pk,
                self.members[4].pk,
            ],
        }
        response = self.client.post("/geno/member/send_mail/select/", post_data)
        self.assertRedirects(
            response, "/geno/member/send_mail/action/", fetch_redirect_response=False
        )

    def form_action_list(self):
        response = self.client.get("/geno/member/send_mail/action/")
        self.assertEqual(response.status_code, 200)
        self.assertInHTML("Member Bill [OpenDocument Vorlage]", response.content.decode())

        post_data = {
            "action": "list",
        }
        response = self.client.post("/geno/member/send_mail/action/", post_data)
        self.assertEqual(response.status_code, 200)

    def form_action_send(self, formal):
        self.reset_mocks()
        prev_geno_formal = settings.GENO_FORMAL
        settings.GENO_FORMAL = formal
        mail.outbox = []

        post_data = {
            "action": "mail_test",
            "template_files": [f"ContentTemplate:{ContentTemplate.objects.get(name='Simple').pk}"],
            "template_mail": f"template_id_{self.email_templates[0].pk}",
            "subject": "Email-Test-Subject",
            "email_sender": MemberMailActionForm.email_sender_choices[0],
            "email_copy": "bcc-copy@example.com",
            # change_attribute	""
            # change_attribute_value	""
            # change_genattribute	""
            # change_genattribute_value	""
        }
        response = self.client.post("/geno/member/send_mail/action/", post_data)
        self.assertEqual(response.status_code, 200)

        ## Check mails
        self.assertEmailSent(4, "Email-Test-Subject", "Liebe Anna\n\nDies ist ein Test für dich.")
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Anna_Simple.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")

        ## Check document creation (mocked)
        self.assertMocksCallCount(4)

        current_year = datetime.datetime.now().year
        self.assertFillTemplateCalledWith(
            call_index=0,
            expected_context_items={
                "organisation": None,
                "vorname": "Anna",
                "name": "Muster",
                "strasse": "Beispielweg 1",
                "wohnort": "3000 Bern",
                "anrede": "Liebe Anna",
                "share_count": None,
                "jahr": f"{current_year}",
            },
        )

        ## Sie
        if formal:
            self.assertFillTemplateCalledWith(
                call_index=1,
                expected_context_items={
                    "organisation": None,
                    "anrede": "Sehr geehrter Herr Muster",
                },
            )
        else:
            self.assertFillTemplateCalledWith(
                call_index=1,
                expected_context_items={
                    "organisation": None,
                    "anrede": "Lieber Herr Muster",
                },
            )

        ## Organisation ohne Namen
        self.assertFillTemplateCalledWith(
            call_index=2,
            expected_context_items={
                "organisation": "WBG Test",
                "anrede": "Liebe WBG Test",
            },
        )

        ## Organisation mit Namen
        self.assertFillTemplateCalledWith(
            call_index=3,
            expected_context_items={
                "organisation": "WBG Test",
                "anrede": "Liebe WBG Test, Lieber Ernst",
            },
        )

        settings.GENO_FORMAL = prev_geno_formal

    def test_send_member_bill(self):
        self.form_filter_active_members()
        self.form_select_members()
        self.form_action_list()
        self.form_action_send(formal=False)
        self.form_action_send(formal=True)


@tag("slow-test")
class DocumentCreationTest(GenoAdminTestCase):
    def test_libreoffice_template_processing_and_odt2pdf(self):
        content_template = ContentTemplate.objects.get(name="Simple")
        ctx = self.members[1].name.get_context()

        tmp_dir = f"/tmp/django_pod_{settings.GENO_ID}"
        output_odt_file = fill_pod_template(content_template.file.path, ctx, output_format="odt")
        self.assertRegex(output_odt_file, rf"^{tmp_dir}/django_pod_\w+\.odt$")

        output_pdf_file = odt2pdf(output_odt_file, "document_creation_test")
        self.assertRegex(output_pdf_file, rf"^{tmp_dir}/django_pod_\w+\.pdf$")

        current_year = datetime.datetime.now().year
        expected = f"""General:
<adr-line1>: Anna Muster
<adr-line2>: Beispielweg 1
<adr-line3>: 3000 Bern
<anrede>: Liebe Anna
Share context:
Billing context:
<jahr>: {current_year}
"""
        self.assertInPDF(output_pdf_file, expected)


class DocumentContextTests(GenoAdminTestCase):
    def test_get_context_data_for_share_with_payment_date(self):
        share = Share.objects.create(
            name=self.addresses[0],
            value=Decimal("100.00"),
            quantity=1,
            share_type=self.sharetypes[0],
            payment_date=datetime.date(2000, 1, 2),
            effective_from=datetime.date(2000, 1, 1),
        )
        ret = get_context_data("shareconfirm", share.id, {})
        context = ret["context"]
        self.assertEqual(context["date"], "01.01.2000")
        self.assertEqual(context["payment_date"], "02.01.2000")
        self.assertEqual(context["datum_zahlung"], "02.01.2000")  # legacy variable
        self.assertFalse(context["is_first_share"])

    def test_get_context_data_for_share_without_payment_date(self):
        share = Share.objects.create(
            name=self.addresses[0],
            value=Decimal("100.00"),
            quantity=1,
            share_type=self.sharetypes[0],
            payment_date=None,
            effective_from=datetime.date(2000, 1, 1),
        )
        ret = get_context_data("shareconfirm", share.id, {})
        context = ret["context"]
        self.assertEqual(context["date"], "01.01.2000")
        self.assertEqual(context["payment_date"], "")
        self.assertEqual(context["datum_zahlung"], "")  # legacy variable
        self.assertFalse(context["is_first_share"])

    def test_get_context_data_for_first_share_of_member(self):
        address = Address.objects.create(name="Member", first_name="New")
        _member = Member.objects.create(name=address, date_join=datetime.date(2000, 1, 1))
        share = Share.objects.create(
            name=address,
            value=Decimal("100.00"),
            quantity=1,
            share_type=self.sharetypes[0],  # Anteilschein
            payment_date=datetime.date(2000, 1, 2),
        )
        ret = get_context_data("shareconfirm", share.id, {})
        context = ret["context"]
        self.assertTrue(context["is_first_share"])
        self.assertEqual(context["datum_eintritt"], "01.01.2000")
        self.assertEqual(context["betreff"], "Bestätigung Anteilscheine/Mitgliedschaft")


class DocumentFormFilterTest(GenoAdminTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.test_members = []
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="no_invoice")
        )  # 0
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="invoice_catA_old")
        )  # 1
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="invoice_catA_med")
        )  # 2
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="invoice_catA_med_consolidated")
        )  # 3
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="invoice_catA_new")
        )  # 4
        cls.test_members.append(
            Address.objects.create(name="Filtertest", first_name="invoice_catB_new")
        )  # 5

        cls.catA = InvoiceCategory.objects.create(name="catA", reference_id=80)
        cls.catB = InvoiceCategory.objects.create(name="catB", reference_id=81)

        Invoice.objects.create(
            name="Test",
            person=cls.test_members[0],
            invoice_type="Payment",
            invoice_category=cls.catA,
            date=datetime.date(2000, 1, 1),
            amount=Decimal("1.0"),
        )
        Invoice.objects.create(
            name="Test",
            person=cls.test_members[1],
            invoice_type="Invoice",
            invoice_category=cls.catA,
            date=datetime.date(2000, 1, 1),
            amount=Decimal("1.0"),
        )
        Invoice.objects.create(
            name="Test",
            person=cls.test_members[2],
            invoice_type="Invoice",
            invoice_category=cls.catA,
            date=datetime.date(2000, 1, 10),
            amount=Decimal("1.0"),
        )
        Invoice.objects.create(
            name="Test",
            person=cls.test_members[3],
            invoice_type="Invoice",
            invoice_category=cls.catA,
            date=datetime.date(2000, 1, 10),
            amount=Decimal("1.0"),
            consolidated=True,
        )
        Invoice.objects.create(
            name="Test",
            person=cls.test_members[4],
            invoice_type="Invoice",
            invoice_category=cls.catA,
            date=datetime.date(2000, 1, 20),
            amount=Decimal("1.0"),
        )
        Invoice.objects.create(
            name="Test",
            person=cls.test_members[5],
            invoice_type="Invoice",
            invoice_category=cls.catB,
            date=datetime.date(2000, 1, 20),
            amount=Decimal("1.0"),
        )

    def assertInvoiceFilter(self, filterspec, members_include):
        post_data = {
            "base_dataset": "addresses",
            "select_attributeA_value": "--OHNE--",
            "select_attributeB_value": "--OHNE--",
            "select_flag_01": "none",
            "select_flag_02": "none",
            "select_flag_03": "none",
            "select_flag_04": "none",
            "select_flag_05": "none",
            "filter_invoice": "none",
            "filter_invoice_category": "",
            "filter_invoice_consolidated": "none",
            "filter_invoice_daterange_min": "",
            "filter_invoice_daterange_max": "",
        }
        post_data.update(filterspec)
        response = self.client.post("/geno/member/send_mail/", post_data)
        # self.assertInHTML("OJWOIFJOIJ", response.content.decode())
        self.assertRedirects(response, "/geno/member/send_mail/select/")

        response2 = self.client.get("/geno/member/send_mail/select/")
        self.assertEqual(response2.status_code, 200)
        for member in self.test_members:
            if member.first_name in members_include:
                self.assertInHTML(f"Filtertest, {member.first_name}", response2.content.decode())
            else:
                self.assertNotInHTML(
                    f"Filtertest, {member.first_name}", response2.content.decode()
                )

    def test_invoice_filter_none(self):
        self.assertInvoiceFilter(
            {},
            [
                "no_invoice",
                "invoice_catA_old",
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
                "invoice_catA_new",
                "invoice_catB_new",
            ],
        )

    def test_invoice_filter_any(self):
        self.assertInvoiceFilter(
            {"filter_invoice": "include"},
            [
                "invoice_catA_old",
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
                "invoice_catA_new",
                "invoice_catB_new",
            ],
        )

    def test_invoice_filter_any_exclude(self):
        self.assertInvoiceFilter(
            {"filter_invoice": "exclude"},
            [
                "no_invoice",
            ],
        )

    def test_invoice_filter_catA(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
            },
            [
                "invoice_catA_old",
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
                "invoice_catA_new",
            ],
        )

    def test_invoice_filter_catA_exclude(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "exclude",
                "filter_invoice_category": self.catA.id,
            },
            [
                "no_invoice",
                "invoice_catB_new",
            ],
        )

    def test_invoice_filter_catA_NOT_consolidated(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
                "filter_invoice_consolidated": "false",
            },
            [
                "invoice_catA_old",
                "invoice_catA_med",
                "invoice_catA_new",
            ],
        )

    def test_invoice_filter_catA_consolidated(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
                "filter_invoice_consolidated": "true",
            },
            [
                "invoice_catA_med_consolidated",
            ],
        )

    def test_invoice_filter_catA_range_older(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
                "filter_invoice_daterange_max": "15.01.2000",
            },
            [
                "invoice_catA_old",
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
            ],
        )

    def test_invoice_filter_catA_range_newer(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
                "filter_invoice_daterange_min": "05.01.2000",
            },
            [
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
                "invoice_catA_new",
            ],
        )

    def test_invoice_filter_catA_range_inside(self):
        self.assertInvoiceFilter(
            {
                "filter_invoice": "include",
                "filter_invoice_category": self.catA.id,
                "filter_invoice_daterange_min": "05.01.2000",
                "filter_invoice_daterange_max": "15.01.2000",
            },
            [
                "invoice_catA_med",
                "invoice_catA_med_consolidated",
            ],
        )


@tag("slow-test")
class DocumentProcessTest(GenoAdminTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        geno_testdata.create_contracts(cls)

    def setUp(self):
        super().setUp()
        self.data = {
            "action": "list",  # mail, mail_test, makezip, makezip_pdf, list_xls
            "template_mail": None,
            "subject": "DocumentProcessTest Subject",
            "email_sender": "documentprocesstest@example.com",
            "email_copy": "bcctest@example.com",
            "template_files": [],
            "members": [],
            "change_attribute": None,
            "change_attribute_value": "newAttVal",
            "change_genattribute": None,
            "change_genattribute_value": "newGenAttVal",
        }
        self.year = datetime.datetime.now().year

    def setup_members(self):
        for member in self.members[0:5]:
            self.data["members"].append(
                {
                    "id": member.pk,
                    "member": str(member),
                    "extra_info": "EXTRA_INFO_TEST",
                    "member_type": "member",
                }
            )

    def setup_addresses(self, addresses=None):
        if not addresses:
            addresses = self.addresses[0:5]
        for address in addresses:
            self.data["members"].append(
                {
                    "id": address.pk,
                    "member": str(address),
                    "extra_info": "",
                    "member_type": "address",
                }
            )

    def setup_contracts(self):
        for address in self.addresses[0:5]:
            contract = address.address_contracts.first()
            if contract:
                self.data["members"].append(
                    {
                        "id": address.pk,
                        "contract_id": contract.id,
                        "member": str(address),
                        "extra_info": None,
                        "member_type": "address",
                    }
                )

    def assertResultCount(self, results, n_success, n_warnings, n_errors):
        if "success" in results or n_success:
            self.assertEqual(len(results["success"]), n_success)
        if "warnings" in results or n_warnings:
            self.assertEqual(len(results["warnings"]), n_warnings)
        if "errors" in results or n_errors:
            self.assertEqual(len(results["errors"]), n_errors)

    def assertInResults(self, results, info, logs=None):
        if logs is None:
            logs = []
        for res in results:
            # print(f"Checking: {res['info']}")
            if res["info"] == info:
                if logs:
                    for log in logs:
                        if log not in res["objects"]:
                            raise AssertionError(
                                f"Log {log} not found in result {res['info']}: {res['objects']}."
                            )
                elif logs == [] and "objects" in res:
                    self.assertEqual(res["objects"], [])
                return
        raise AssertionError(f"Result {info} not found in {results}.")

    def test_empty_list(self):
        ret = self.run_mailer()
        self.assertResultCount(ret, 0, 0, 0)

    def test_list(self):
        self.setup_members()
        ret = self.run_mailer()
        self.assertResultCount(ret, len(self.data["members"]) - 1, 1, 0)
        self.assertInResults(
            ret["success"], "Muster, Hans - EXTRA_INFO_TEST (hans.muster@example.com)"
        )
        self.assertInResults(
            ret["warnings"],
            "Noaddress, Harry - EXTRA_INFO_TEST ()",
            logs=["WARNUNG: Keine Adresse/Ort vorhanden!"],
        )

    def test_list_xls(self):
        self.setup_members()
        self.data["action"] = "list_xls"
        ret = self.run_mailer()
        self.assertTrue(isinstance(ret, HttpResponse))
        self.assertEqual(
            ret.headers["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    # @patch('geno.exporter.export_data_to_xls')
    # def test_list_xls_mock(self, mock_export):
    #    self.setup_members()
    #    self.data['action'] = "list_xls"
    #    ret = send_member_mail_process(self.data)
    #    mock_export.assert_called_with(
    #        "PdfGenerator: Warning: File invalid.pdf does not exist. Can't merge it."
    #    )

    def test_change_member_attribute(self):
        at = MemberAttributeType.objects.create(name="TestAttribute", description="Test")
        MemberAttribute.objects.create(
            member=self.members[0],
            attribute_type=at,
            date=datetime.date(2000, 1, 1),
            value="oldAttVal",
        )

        self.setup_members()
        self.data["change_attribute"] = at
        ret = self.run_mailer()
        self.assertResultCount(ret, len(self.data["members"]) - 1, 1, 0)
        self.assertInResults(
            ret["success"],
            "Muster, Hans - EXTRA_INFO_TEST (hans.muster@example.com)",
            logs=['Mitglieder-Attribut "TestAttribute" geändert: "oldAttVal" -> "newAttVal"'],
        )
        self.assertInResults(
            ret["warnings"],
            "Noaddress, Harry - EXTRA_INFO_TEST ()",
            logs=[
                "WARNUNG: Keine Adresse/Ort vorhanden!",
                'Mitglieder-Attribut "TestAttribute" geändert: "(Kein)" -> "newAttVal"',
            ],
        )

        newatt = MemberAttribute.objects.get(member=self.members[0], attribute_type=at)
        self.assertEqual(newatt.value, "newAttVal")
        self.assertEqual(newatt.date, datetime.date.today())
        newatt = MemberAttribute.objects.get(member=self.members[1], attribute_type=at)
        self.assertEqual(newatt.value, "newAttVal")
        self.assertEqual(newatt.date, datetime.date.today())

    def test_change_generic_attribute(self):
        GenericAttribute.objects.create(
            name="GenTestAttr", content_object=self.addresses[0], value="oldGenAttVal"
        )

        self.setup_addresses()
        self.data["change_genattribute"] = "GenTestAttr"
        ret = self.run_mailer()
        self.assertResultCount(ret, len(self.data["members"]) - 1, 1, 0)
        self.assertInResults(
            ret["success"],
            "Muster, Hans -  (hans.muster@example.com)",
            logs=['Allg.Attribut "GenTestAttr" geändert: "oldGenAttVal" -> "newGenAttVal"'],
        )
        self.assertInResults(
            ret["warnings"],
            "Noaddress, Harry -  ()",
            logs=[
                "WARNUNG: Keine Adresse/Ort vorhanden!",
                'Allg.Attribut "GenTestAttr" geändert: "(Kein)" -> "newGenAttVal"',
            ],
        )

        newadr = Address.objects.get(pk=self.addresses[0].id)
        self.assertEqual(newadr.attributes.all()[0].value, "newGenAttVal")
        self.assertEqual(newadr.attributes.all()[0].date, datetime.date.today())
        newadr = Address.objects.get(pk=self.addresses[1].id)
        self.assertEqual(newadr.attributes.all()[0].value, "newGenAttVal")
        self.assertEqual(newadr.attributes.all()[0].date, datetime.date.today())

    def test_send_test_mail(self):
        self.setup_members()
        self.data["action"] = "mail_test"
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        ret = self.run_mailer()
        self.assertResultCount(ret, len(self.data["members"]) - 1, 1, 0)
        self.assertInResults(
            ret["success"],
            "Muster, Hans - EXTRA_INFO_TEST (hans.muster@example.com)",
            logs=["Email an &quot;Hans Muster&quot; &lt;bcctest@example.com&gt; geschickt."],
        )
        self.assertInResults(
            ret["warnings"],
            "Noaddress, Harry - EXTRA_INFO_TEST ()",
            logs=["KEIN EMAIL GESENDET! Grund: Keine Email-Adresse vorhanden."],
        )

        self.assertEmailSent(
            4,
            4 * ["DocumentProcessTest Subject"],
            "Sehr geehrter Herr Muster\n\nDies ist ein Test für Sie.",
            4 * ["bcctest@example.com"],
        )
        self.assertEqual(mail.outbox[0].from_email, "documentprocesstest@example.com")
        self.assertEqual(mail.outbox[0].bcc, [])

    @patch("geno.models.Address.get_mail_recipient")
    def test_send_mail_recipient(self, mock_get_mail_recipient):
        mock_get_mail_recipient.return_value = '"Mocky Mock" <mock@example.com>'
        self.setup_members()
        self.data["action"] = "mail"
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        ret = self.run_mailer()
        self.assertInResults(
            ret["success"],
            "Muster, Hans - EXTRA_INFO_TEST (hans.muster@example.com)",
            logs=["Email an &quot;Mocky Mock&quot; &lt;mock@example.com&gt; geschickt."],
        )

        self.assertEmailSent(
            4,
            4 * ["DocumentProcessTest Subject"],
            "Sehr geehrter Herr Muster\n\nDies ist ein Test für Sie.",
            4 * ["mock@example.com"],
        )
        self.assertEqual(mail.outbox[0].from_email, "documentprocesstest@example.com")
        self.assertEqual(mail.outbox[0].bcc, ["bcctest@example.com"])
        self.assertEqual(len(mail.outbox[0].attachments), 0)
        self.assertEqual(len(mail.outbox[0].alternatives), 0)

    def test_send_mail_html(self):
        self.setup_members()
        self.data["action"] = "mail"
        self.data["template_mail"] = f"template_id_{self.email_templates[1].pk}"
        self.run_mailer()
        self.assertEmailSent(
            4,
            4 * ["DocumentProcessTest Subject"],
            "Sehr geehrter Herr Muster\n\nAnbei die Rechnung.",
        )
        self.assertEqual(len(mail.outbox[0].alternatives), 1)
        self.assertEqual("text/html", mail.outbox[0].alternatives[0][1], "text/html")
        self.assertIn(
            "<html><body><p>Sehr geehrter Herr Muster</p><p>Anbei die Rechnung.</p></body></html>",
            mail.outbox[0].alternatives[0][0],
        )

    def send_with_templates(self, templates, action="mail"):
        template_list = [templates] if isinstance(templates, str) else templates
        self.data["action"] = action
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        self.data["template_files"] = [
            f"ContentTemplate:{ContentTemplate.objects.get(name=name).pk}"
            for name in template_list
        ]
        return self.run_mailer()

    def run_mailer(self, data=None):
        if data is None:
            data = self.data
        from geno.mail import DocumentMailer

        dry_run = data.get("action") == "mail_test"
        mailer = DocumentMailer(dry_run=dry_run)
        return mailer.send_member_mail_process(data)

    def test_send_mail_singlefile(self):
        """One PDF files attached."""
        self.setup_members()
        self.send_with_templates("Test PDF1")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "TestPDF1.pdf")  # testpdf_b1.pdf
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(mail.outbox[0].attachments[0][1], "B1")

    def test_send_mail_twofiles(self):
        """Two PDF files attached."""
        self.setup_members()
        self.send_with_templates(("Test PDF1", "Test PDF2"))
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 2)
        self.assertEqual(len(mail.outbox[1].attachments), 2)
        self.assertEqual(mail.outbox[0].attachments[0][0], "TestPDF1.pdf")  # testpdf_b1.pdf
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertEqual(mail.outbox[0].attachments[1][0], "TestPDF2.pdf")  # testpdf_c1.pdf
        self.assertEqual(mail.outbox[0].attachments[1][2], "application/pdf")
        self.assertInPDF(mail.outbox[0].attachments[0][1], "B1")
        self.assertInPDF(mail.outbox[0].attachments[1][1], "C1")

    def test_send_mail_document_simple(self):
        """Documents are created with simple context only."""
        self.setup_members()
        self.send_with_templates("Simple")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_Simple.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_amount>: \n",
                "<n_shares>: \n",
            ],
        )
        self.assertNotInPDF(
            mail.outbox[0].attachments[0][1], "Zahlbar durch"
        )  # Make sure there is no QR-bill

    def test_send_mail_document_statement(self):
        """Documents are created with statement context only."""
        self.setup_members()
        self.send_with_templates("Statement")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_Statement.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_amount>: \n",
                "<n_shares>: 4 Anteilscheine\n",
            ],
        )
        self.assertNotInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch",  # Make sure there is no QR-bill
                "<share_count>",
            ],
        )

    def test_send_mail_document_bill(self):
        """Documents are created with billing (default) context only."""
        self.setup_members()
        self.send_with_templates("Bill")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_Bill.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_text>: Standard-Rechnungstext\n",
                "<member_bill_amount>: 9.95\n",
                "<n_shares>: \n",
            ],
        )
        self.assertNotInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch",  # Make sure there is no QR-bill
                "<share_count>",
            ],
        )

    def test_send_mail_document_memberbill(self):
        """Documents are created with billing (member) context only."""
        self.setup_members()
        self.send_with_templates("Member Bill")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_MemberBill.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_text>: Rechnung-Flag01\n",
                "<member_bill_amount>: 10.00\n",
                "<share_count>: 1\n",  ## Anteilschein freiwillig
                "<n_shares>: \n",
            ],
        )
        self.assertNotInPDF(
            mail.outbox[0].attachments[0][1], "Zahlbar durch"
        )  # Make sure there is no QR-bill

    def test_send_mail_document_qrbill(self):
        """Documents are created with IBAN and QR-infotext and amount."""
        self.setup_members()
        self.send_with_templates("QR-Bill")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_QR-Bill.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster\nBeispielweg 1\nCH-3000 Bern",
                (
                    "Konto / Zahlbar an\n"
                    "CH56 0483 5012 3456 7800 9\n"  # Not QR-IBAN
                    "Genossenschaft Musterweg\n"
                    "Musterweg 1\n"
                    "CH-3000 Bern\n"
                ),
                f"Zusätzliche Informationen\nQR-Infotext {self.year}",
                "Betrag\nCHF\n9.95",
            ],
        )
        self.assertEqual(Invoice.objects.count(), 0)

    def test_send_mail_document_qrbill_noamount(self):
        """Documents are created with IBAN without QR-infotext/amount."""
        self.setup_members()
        self.send_with_templates("QR-Bill Noamount")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillNoamount.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH56 0483 5012 3456 7800 9",  # Not QR-IBAN
                "Betrag\nCHF\nAnnahmestelle",  # No amount
            ],
        )
        self.assertNotInPDF(mail.outbox[0].attachments[0][1], "Zusätzliche Informationen")
        self.assertEqual(Invoice.objects.count(), 0)

    def test_send_mail_document_qrbill_ref(self):
        """
        Documents and invoices are created with QR-IBAN, Ref.Nr for address,
        QR-infotext and amount.
        """
        self.setup_members()
        self.send_with_templates("QR-Bill Ref")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillRef.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        invoice = Invoice.objects.first()
        self.assertEqual(Invoice.objects.count(), 4)
        self.assertEqual(invoice.amount, Decimal("9.95"))
        self.assertEqual(invoice.invoice_type, "Invoice")
        self.assertEqual(invoice.invoice_category.reference_id, 77)
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster\nBeispielweg 1\nCH-3000 Bern",
                (
                    "Konto / Zahlbar an\n"
                    "CH64 3196 1000 0044 2155 7\n"  # QR-IBAN
                    "Genossenschaft Musterweg\n"
                    "Musterweg 1\n"
                    "CH-3000 Bern\n"
                ),
                f"Referenz\n77 00000 {invoice.id:05} 00000 {self.addresses[0].id:05} {self.year}",
                f"Zusätzliche Informationen\nQR-Infotext {self.year}",
                "Betrag\nCHF\n9.95",
            ],
        )

    def test_send_mail_document_qrbill_ref_dryrun(self):
        """
        Documents are created with QR-IBAN, Ref.Nr for address, QR-infotext and amount,
        but no invoices (dry-run).
        """
        self.setup_members()
        self.send_with_templates("QR-Bill Ref", action="mail_test")
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillRef.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH64 3196 1000 0044 2155 7",  # QR-IBAN
                f"Referenz\n77 99999 99999 00000 {self.addresses[0].id:05} {self.year}",
                f"Zusätzliche Informationen\nQR-Infotext {self.year}",
                "Betrag\nCHF\n9.95",
            ],
        )
        self.assertEqual(Invoice.objects.count(), 0)

    def test_send_mail_document_qrbill_ref_contract_no_contract_failure(self):
        """Document creation fails if there is no contract."""
        self.setup_members()
        ret = self.send_with_templates("QR-Bill Ref Contract")
        self.assertResultCount(ret, 0, 0, 1)
        self.assertEmailSent(0)

    def test_send_mail_document_qrbill_ref_contract_noamount(self):
        """
        Documents are created with QR-IBAN, Ref.Nr for contract, QR-info: only rental, NO amount.
        """
        self.setup_contracts()
        self.send_with_templates("QR-Bill Ref Contract Noamount")
        self.assertEmailSent(2)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(
            mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillRefContractNoamount.pdf"
        )
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH64 3196 1000 0044 2155 7",  # QR-IBAN
                f"Referenz\n12 00000 00000 00000 {self.contracts[0].id:05} {self.year}",
                "Zusätzliche Informationen\n/ Whg. 001a/001b",  # TODO: remove slash?
                "Betrag\nCHF\nAnnahmestelle",
            ],
        )
        self.assertEqual(Invoice.objects.count(), 0)

    def test_send_mail_document_qrbill_ref_contract_noamount_dryrun(self):
        """
        Documents are created with QR-IBAN, Ref.Nr for contract,
        QR-info: only rental, NO amount (dry-run).
        """
        self.setup_contracts()
        self.send_with_templates("QR-Bill Ref Contract Noamount", action="mail_test")
        self.assertEmailSent(2)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(
            mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillRefContractNoamount.pdf"
        )
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH64 3196 1000 0044 2155 7",  # QR-IBAN
                f"Referenz\n12 00000 00000 00000 {self.contracts[0].id:05} {self.year}",
                "Zusätzliche Informationen\n/ Whg. 001a/001b",  # TODO: remove slash?
                "Betrag\nCHF\nAnnahmestelle",
            ],
        )
        self.assertEqual(Invoice.objects.count(), 0)

    def test_send_mail_document_qrbill_ref_contract(self):
        """
        Documents and invoices are created with QR-IBAN, Ref.Nr for contract,
        QR-infotext+rental and amount.
        """
        self.setup_contracts()
        self.send_with_templates("QR-Bill Ref Contract")
        self.assertEmailSent(2)
        self.assertEqual(len(mail.outbox[0].attachments), 1)
        self.assertEqual(len(mail.outbox[1].attachments), 1)
        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_QR-BillRefContract.pdf")
        self.assertEqual(mail.outbox[0].attachments[0][2], "application/pdf")
        invoice = Invoice.objects.first()
        self.assertEqual(invoice.amount, Decimal("9.95"))
        self.assertEqual(invoice.invoice_type, "Invoice")
        self.assertEqual(invoice.invoice_category.reference_id, 12)
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH64 3196 1000 0044 2155 7",  # QR-IBAN
                f"Referenz\n12 00000 {invoice.id:05} 00000 {self.contracts[0].id:05} {self.year}",
                f"Zusätzliche Informationen\nQR-Infotext {self.year} / Whg. 001a/001b",
                "Betrag\nCHF\n9.95",
            ],
        )
        self.assertEqual(Invoice.objects.count(), 2)

    def test_send_mail_multiple_documents_multiple_contexts(self):
        """
        Multiple documents are created with the correct context:
        statement + fileA + billing IBAN + fileB + billing QR-IBAN
        """
        self.setup_members()
        self.send_with_templates(("Statement", "Test PDF1", "QR-Bill", "Test PDF2", "QR-Bill Ref"))
        self.assertEmailSent(4)
        self.assertEqual(len(mail.outbox[0].attachments), 5)
        self.assertEqual(len(mail.outbox[1].attachments), 5)

        self.assertEqual(mail.outbox[0].attachments[0][0], "Muster_Hans_Statement.pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_amount>: \n",
                "<n_shares>: 4 Anteilscheine\n",
            ],
        )
        self.assertNotInPDF(
            mail.outbox[0].attachments[0][1],
            [
                "Zahlbar durch",  # Make sure there is no QR-bill
                "<share_count>",
            ],
        )

        self.assertEqual(mail.outbox[0].attachments[1][0], "TestPDF1.pdf")  # testpdf_b1.pdf

        self.assertEqual(mail.outbox[0].attachments[2][0], "Muster_Hans_QR-Bill.pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[2][1],
            [
                "<adr-line1>: Hans Muster\n",
                "<member_bill_amount>: 9.95\n",
                "<n_shares>: \n",
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH56 0483 5012 3456 7800 9",  # Not QR-IBAN
                f"Zusätzliche Informationen\nQR-Infotext {self.year}",
                "Betrag\nCHF\n9.95",
            ],
        )

        self.assertEqual(mail.outbox[0].attachments[3][0], "TestPDF2.pdf")  # testpdf_c1.pdf

        self.assertEqual(mail.outbox[0].attachments[4][0], "Muster_Hans_QR-BillRef.pdf")
        self.assertInPDF(
            mail.outbox[0].attachments[4][1],
            [
                "Zahlbar durch\nHans Muster",
                "Konto / Zahlbar an\nCH64 3196 1000 0044 2155 7",  # QR-IBAN
                f"Zusätzliche Informationen\nQR-Infotext {self.year}",
                "Betrag\nCHF\n9.95",
            ],
        )

    ## Already covered by test_send_test_mail
    # def test_skip_no_email:

    def test_skip_manual(self):
        adr_noskip = Address.objects.create(
            name="Noskip", email="noskip@example.com", city_zipcode="3000", city_name="Bern"
        )
        adr_skip = Address.objects.create(
            name="Skip",
            paymentslip=True,
            email="skip@example.com",
            city_zipcode="3000",
            city_name="Bern",
        )
        self.setup_addresses([adr_noskip, adr_skip])

        self.data["action"] = "mail_test"
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        ret = self.run_mailer()
        self.assertResultCount(ret, len(self.data["members"]) - 1, 1, 0)
        self.assertInResults(
            ret["success"],
            "Noskip,  -  (noskip@example.com)",
            logs=["Email an &quot; Noskip&quot; &lt;bcctest@example.com&gt; geschickt."],
        )
        self.assertInResults(
            ret["warnings"],
            "Skip,  -  (skip@example.com)",
            logs=["KEIN EMAIL GESENDET! Grund: Spezialfall (manuelle Bearbeitung)"],
        )

    def test_noskip_manual_zip(self):
        adr_noskip = Address.objects.create(
            name="Noskip", email="noskip@example.com", city_zipcode="3000", city_name="Bern"
        )
        adr_skip = Address.objects.create(
            name="Skip",
            paymentslip=True,
            email="skip@example.com",
            city_zipcode="3000",
            city_name="Bern",
        )
        self.setup_addresses([adr_noskip, adr_skip])
        self.data["template_files"] = [
            f"ContentTemplate:{ContentTemplate.objects.get(name='Simple').pk}"
        ]
        self.data["action"] = "makezip"
        ret = self.run_mailer()
        self.assertTrue(isinstance(ret, HttpResponse))
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.headers["Content-Type"], "application/x-zip-compressed")
        self.assertInZIP(ret.content, 2)

    def test_skip_no_statement_data(self):
        """Skip recipients with no statement data."""
        adr_noskip = Address.objects.create(
            name="Noskip", email="noskip@example.com", city_zipcode="3000", city_name="Bern"
        )
        adr_skip = Address.objects.create(
            name="Skip", email="skip@example.com", city_zipcode="3000", city_name="Bern"
        )
        Share.objects.create(
            name=adr_noskip,
            share_type=self.sharetypes[0],
            payment_date=datetime.date(2000, 2, 15),
            value=1000,
        )
        self.setup_addresses([adr_noskip, adr_skip])

        ret = self.send_with_templates("Statement")
        self.assertEmailSent(1)
        self.assertInResults(
            ret["warnings"],
            "Skip,  -  (skip@example.com)",
            logs=["KEIN EMAIL GESENDET! Grund: Keine Beteiligungen für Kontoauszug."],
        )

    @patch("geno.documents.get_share_statement_data")
    def test_statement_generation_fails(self, mock_get_share_statement_data):
        """Handle failure of statement generation."""
        mock_get_share_statement_data.side_effect = RuntimeError("Test Exception")
        adr_noskip = Address.objects.create(
            name="Noskip", email="noskip@example.com", city_zipcode="3000", city_name="Bern"
        )
        Share.objects.create(
            name=adr_noskip,
            share_type=self.sharetypes[0],
            payment_date=datetime.date(2000, 2, 15),
            value=1000,
        )
        self.setup_addresses([adr_noskip])

        ret = self.send_with_templates("Statement")
        self.assertEmailSent(0)
        self.assertResultCount(ret, 0, 0, 1)
        self.assertInResults(
            ret["errors"],
            "Fehler beim Erstellen der Dokumente: "
            "Fehler beim Erstellen des Kontoauszugs: Test Exception",
        )

    def test_makezip_document_simple(self):
        """Documents are created in a ZIP file with simple context."""
        self.setup_members()
        self.data["action"] = "makezip"
        self.data["template_files"] = [
            f"ContentTemplate:{ContentTemplate.objects.get(name='Simple').pk}"
        ]
        ret = self.run_mailer()
        self.assertEmailSent(0)
        self.assertTrue(isinstance(ret, HttpResponse))
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.headers["Content-Type"], "application/x-zip-compressed")
        self.assertInZIP(ret.content, 5, ["Muster_Hans_Simple.odt"])

    def test_makezip_pdf_document_simple(self):
        """PDF documents are created in a ZIP file with simple context."""
        self.setup_members()
        self.data["action"] = "makezip_pdf"
        self.data["template_files"] = [
            f"ContentTemplate:{ContentTemplate.objects.get(name='Simple').pk}"
        ]
        ret = self.run_mailer()
        self.assertEmailSent(0)
        self.assertTrue(isinstance(ret, HttpResponse))
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.headers["Content-Type"], "application/x-zip-compressed")
        self.assertInZIP(ret.content, 5, ["Muster_Hans_Simple.pdf"])

    def test_documents_saved_after_mail_send(self):
        """Documents are persisted when mail is sent (dry_run=False)."""
        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        self.setup_members()
        self.send_with_templates("Statement", action="mail")
        self.assertEmailSent(4)
        # 4 successful recipients get their documents saved
        self.assertEqual(Document.objects.count(), 4)
        # Verify that at least one document contains data
        doc = Document.objects.first()
        self.assertIsNotNone(doc.name)
        self.assertIsNotNone(doc.doctype)
        self.assertIsNotNone(doc.template)
        self.assertIsNotNone(doc.data)
        self.assertEqual(doc.content_object, self.addresses[0])

    def test_saved_pdf_mail_document_has_pdf_content(self):
        """Documents saved after PDF mail send must contain real PDF bytes, not ODT."""
        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)
        self.setup_members()
        self.send_with_templates("Statement", action="mail")
        self.assertEmailSent(4)
        self.assertEqual(Document.objects.count(), 4)
        doc = Document.objects.first()
        self.assertTrue(doc.name.endswith(".pdf"))
        with doc.file.open("rb") as f:
            header = f.read(5)
        self.assertEqual(header, b"%PDF-")

    def test_documents_not_saved_during_dry_run(self):
        """Documents are not persisted during dry run (mail_test)."""
        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        self.setup_members()
        self.send_with_templates("Statement", action="mail_test")
        self.assertEmailSent(4)
        self.assertEqual(Document.objects.count(), 0)

    def test_documents_saved_in_zip_mode(self):
        """Documents are persisted when creating ZIP files (dry_run=False)."""
        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        self.setup_members()
        self.data["action"] = "makezip"
        self.data["template_files"] = [f"ContentTemplate:{ct_statement.pk}"]
        ret = self.run_mailer()
        self.assertTrue(isinstance(ret, HttpResponse))
        # All 5 members get documents (zip mode does not skip missing emails)
        self.assertEqual(Document.objects.count(), 5)

    def test_saved_pdf_zip_document_has_pdf_content(self):
        """Documents saved after PDF ZIP creation must contain real PDF bytes, not ODT."""
        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)
        self.setup_members()
        self.data["action"] = "makezip_pdf"
        self.data["template_files"] = [f"ContentTemplate:{ct_statement.pk}"]
        ret = self.run_mailer()
        self.assertTrue(isinstance(ret, HttpResponse))
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(Document.objects.count(), 5)
        doc = Document.objects.first()
        self.assertTrue(doc.name.endswith(".pdf"))
        with doc.file.open("rb") as f:
            header = f.read(5)
        self.assertEqual(header, b"%PDF-")

    def test_documents_not_saved_without_content_object(self):
        """Documents are not saved when recipient has no content_object set."""
        ct_bill = ContentTemplate.objects.get(name="Bill")
        self.documenttypes[0].templates.add(ct_bill)

        self.setup_members()
        self.send_with_templates("Bill", action="mail")
        self.assertEmailSent(4)
        # Bill renders but never sets content_object, so save_documents returns early
        self.assertEqual(Document.objects.count(), 0)

    def test_documents_not_saved_for_unknown_content_object(self):
        """save_documents skips unknown content_object types with a warning."""
        from geno.documents import RenderedDocument
        from geno.mail import DocumentMailer, Recipient

        mailer = DocumentMailer(dry_run=False)
        recipient = Recipient(self.addresses[0])
        recipient.content_object = "contract"

        doc = RenderedDocument()
        doc.filename = "test.pdf"
        doc.doctype = self.documenttypes[0]
        doc.context = {"test": "data"}
        doc.content_template = self.contenttemplates[0]
        recipient.documents = [doc]

        self.assertEqual(Document.objects.count(), 0)
        mailer.send_member_mail_process(self.data)
        self.assertEqual(Document.objects.count(), 0)

    def test_document_not_saved_if_doctype_missing(self):
        """save_documents skips individual documents without a doctype."""
        from geno.documents import RenderedDocument
        from geno.mail import DocumentMailer, Recipient

        mailer = DocumentMailer(dry_run=False)
        recipient = Recipient(self.addresses[0])
        recipient.content_object = "address"

        doc = RenderedDocument()
        doc.filename = "test.pdf"
        doc.doctype = None  # Missing doctype
        doc.context = {"test": "data"}
        doc.content_template = self.contenttemplates[0]
        recipient.documents = [doc]

        self.assertEqual(Document.objects.count(), 0)
        mailer.send_member_mail_process(self.data)
        self.assertEqual(Document.objects.count(), 0)

    def test_document_not_saved_if_context_missing(self):
        """save_documents skips individual documents without a context."""
        from geno.documents import RenderedDocument
        from geno.mail import DocumentMailer, Recipient

        mailer = DocumentMailer(dry_run=False)
        recipient = Recipient(self.addresses[0])
        recipient.content_object = "address"

        doc = RenderedDocument()
        doc.filename = "test.pdf"
        doc.doctype = self.documenttypes[0]
        doc.context = None  # Missing context
        doc.content_template = self.contenttemplates[0]
        recipient.documents = [doc]

        self.assertEqual(Document.objects.count(), 0)
        mailer.send_member_mail_process(self.data)
        self.assertEqual(Document.objects.count(), 0)

    def test_add_document_type_without_active_template_raises(self):
        """A DocumentType with no active template raises ValueError."""
        from geno.mail import DocumentMailer

        # Create a DocumentType with no templates at all
        from geno.models import DocumentType

        doctype_no_template = DocumentType.objects.create(
            name="no_template_test", description="Test"
        )

        process = DocumentMailer()
        with self.assertRaises(ValueError) as cm:
            process.add_document_template(f"DocumentType:{doctype_no_template.pk}")

        self.assertIn("hat keine aktive Vorlage", str(cm.exception))

    def test_add_document_type_template_without_file_raises(self):
        """A DocumentType whose active template lacks a file raises ValueError."""
        from geno.mail import DocumentMailer
        from geno.models import ContentTemplate, DocumentType

        # Create a template with no file attached
        template_no_file = ContentTemplate.objects.create(
            name="NoFileTemplate", template_type="OpenDocument"
        )
        doctype_bad = DocumentType.objects.create(name="bad_template_test", description="Test")
        doctype_bad.templates.add(template_no_file)

        process = DocumentMailer()
        with self.assertRaises(ValueError) as cm:
            process.add_document_template(f"DocumentType:{doctype_bad.pk}")

        self.assertIn("Vorlage hat keine Datei hinterlegt", str(cm.exception))

    def test_add_content_template_without_file_raises(self):
        """A ContentTemplate with no file raises ValueError."""
        from geno.mail import DocumentMailer
        from geno.models import ContentTemplate

        template_no_file = ContentTemplate.objects.create(
            name="NoFileContentTemplate", template_type="OpenDocument"
        )

        process = DocumentMailer()
        with self.assertRaises(ValueError) as cm:
            process.add_document_template(f"ContentTemplate:{template_no_file.pk}")

        self.assertIn("hat keine Datei hinterlegt", str(cm.exception))

    def test_render_falls_back_to_template_document_type(self):
        """When doctype is not set, render() falls back to the template's first active DocumentType."""
        from geno.documents import DocumentTemplate, Recipient

        ct_statement = ContentTemplate.objects.get(name="Statement")
        # Link the 'invoice' DocumentType to the Statement template so it becomes the fallback
        self.documenttypes[0].templates.add(ct_statement)
        # Build a recipient that will have content_object set during rendering
        recipient = Recipient(self.members[0].name, member=self.members[0])
        recipient.content_object = "address"

        template = DocumentTemplate(ct_statement, doctype=None, output_format="odt")
        output = template.render(recipient)

        self.assertEqual(output.doctype, self.documenttypes[0])
        self.assertEqual(output.content_template, ct_statement)

    def test_render_preserves_explicit_doctype(self):
        """An explicitly passed doctype is preserved and not overridden by the fallback."""
        from geno.documents import DocumentTemplate, Recipient
        from geno.models import DocumentType

        ct_statement = ContentTemplate.objects.get(name="Statement")
        # Create an additional DocumentType which will be linked to the template
        doctype_linked = DocumentType.objects.create(
            name="linked_doctype", description="Linked DocumentType"
        )
        doctype_linked.templates.add(ct_statement)

        recipient = Recipient(self.members[0].name, member=self.members[0])
        recipient.content_object = "address"

        # Pass the first DocumentType explicitly
        template = DocumentTemplate(
            ct_statement, doctype=self.documenttypes[0], output_format="odt"
        )
        output = template.render(recipient)

        # Should keep the explicit doctype, not fall back to the linked DocumentType
        self.assertEqual(output.doctype, self.documenttypes[0])

    def test_render_fallback_no_active_document_type(self):
        """If no doctype is set and the template has no active DocumentType, output.doctype stays None."""
        from geno.documents import DocumentTemplate
        from geno.mail import DocumentMailer, Recipient

        ct_bill = ContentTemplate.objects.get(name="Bill")
        # Ensure Bill has no document types linked
        ct_bill.document_types.clear()

        recipient = Recipient(self.members[0].name, member=self.members[0])
        recipient.content_object = "address"

        template = DocumentTemplate(ct_bill, doctype=None, output_format="odt")
        output = template.render(recipient)

        self.assertIsNone(output.doctype)

        # Consequently save_documents should skip this document
        mailer = DocumentMailer(dry_run=False)
        recipient.documents = [output]
        mailer.send_member_mail_process(self.data)
        self.assertEqual(Document.objects.count(), 0)

    def test_context_encoder_serializes_model_instance(self):
        """_ContextEncoder converts Django Model instances to their string representation."""
        import json

        from geno.documents import _ContextEncoder
        from geno.models import Address

        address = Address.objects.create(name="Encoder", first_name="Test")
        context = {"address": address, "plain": "value"}

        result = json.dumps(context, cls=_ContextEncoder)
        # address should be the string representation, not an object
        self.assertIn(f'"address": "{str(address)}"', result)
        self.assertIn('"plain": "value"', result)

    def test_context_encoder_falls_back_for_non_models(self):
        """_ContextEncoder falls back to DjangoJSONEncoder for non-Model objects."""
        import decimal
        import json

        from geno.documents import _ContextEncoder

        context = {"amount": decimal.Decimal("9.95"), "date": datetime.date(2024, 1, 15)}

        result = json.dumps(context, cls=_ContextEncoder)
        self.assertIn('"amount": "9.95"', result)
        self.assertIn('"date": "2024-01-15"', result)

    def test_context_encoder_nested_context_with_models(self):
        """_ContextEncoder handles nested contexts containing model instances."""
        import json

        from geno.documents import _ContextEncoder

        context = {
            "bill": [
                ("1 Anteilschein", "Fr. 1000"),
                ("Zusatz", "Fr. 500"),
            ],
            "debtor": self.addresses[0],
            "nested": {"inner_model": self.members[0]},
        }

        result = json.dumps(context, cls=_ContextEncoder)
        self.assertIn(f'"debtor": "{str(self.addresses[0])}"', result)
        self.assertIn(f'"inner_model": "{str(self.members[0])}"', result)
        self.assertIn('["1 Anteilschein", "Fr. 1000"]', result)

    def test_mail_sending_failure(self):
        """Recipients are marked as failed when email sending raises an exception."""
        from geno.mail import DocumentMailer

        self.setup_members()
        self.data["action"] = "mail"
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        mailer = DocumentMailer(dry_run=False)
        with patch("geno.mail.DocumentMailer.send_email") as mock_send_email:
            mock_send_email.side_effect = RuntimeError("SMTP connection refused")
            ret = mailer.send_member_mail_process(self.data)
        # 4 recipients with email fail; Harry is skipped for no email
        self.assertResultCount(ret, 0, 1, 4)
        self.assertEmailSent(0)
        self.assertInResults(
            ret["errors"],
            "Muster, Hans - EXTRA_INFO_TEST (hans.muster@example.com)",
            logs=[
                "Konnte mail an Muster, Hans (member) nicht schicken!!! Fehler: SMTP connection refused"
            ],
        )
        self.assertInResults(
            ret["warnings"],
            "Noaddress, Harry - EXTRA_INFO_TEST ()",
            logs=["KEIN EMAIL GESENDET! Grund: Keine Email-Adresse vorhanden."],
        )

    def test_document_create_failure_does_not_stop_zip_processing(self):
        """A Document creation failure for one recipient does not abort
        ZIP processing: later recipients' documents are still created."""
        from geno.documents import DocumentGenerator
        from geno.mail import DocumentMailer

        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        self.setup_members()
        self.data["action"] = "makezip"
        self.data["template_files"] = [f"ContentTemplate:{ct_statement.pk}"]

        real_create = DocumentGenerator.create_document
        state = {"n": 0}

        def failing_create(self, *args, **kwargs):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("simulated DB failure")
            return real_create(self, *args, **kwargs)

        mailer = DocumentMailer(dry_run=False)

        with patch("geno.documents.DocumentGenerator.create_document", new=failing_create):
            ret = mailer.send_member_mail_process(self.data)

        self.assertTrue(isinstance(ret, HttpResponse))
        # Check that four of the five documents were successfully created
        self.assertEqual(Document.objects.count(), 4)

    def test_document_create_failure_does_not_stop_mail_processing(self):
        """A Document creation failure for one recipient does not abort
        mail sending: later recipients still get their mails sent and docs saved."""
        from geno.documents import DocumentGenerator
        from geno.mail import DocumentMailer

        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        self.setup_members()
        self.data["action"] = "mail"
        self.data["template_mail"] = f"template_id_{self.email_templates[0].pk}"
        self.data["template_files"] = [f"ContentTemplate:{ct_statement.pk}"]

        real_create = DocumentGenerator.create_document
        state = {"n": 0}

        def failing_create(self, *args, **kwargs):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("simulated DB failure")
            return real_create(self, *args, **kwargs)

        mailer = DocumentMailer(dry_run=False)
        with patch("geno.documents.DocumentGenerator.create_document", new=failing_create):
            ret = mailer.send_member_mail_process(self.data)

        # Confirm that all four e-mails are successfully sent
        self.assertEmailSent(4)
        # One Document should have failed to save, and the recipient should be logged
        self.assertEqual(Document.objects.count(), 3)
        error_entry = next(e for e in ret["errors"] if "Muster, Hans" in e["info"])
        self.assertTrue(any("simulated DB failure" in entry for entry in error_entry["objects"]))

    def test_mail_sending_failure_with_invoice_rollback(self):
        """Invoices created during rendering are deleted when mail sending fails."""
        self.setup_members()

        def mock_add_invoice(*args, **kwargs):
            return Invoice.objects.create(
                name="Mock Invoice",
                invoice_category=self.invoicecategories[0],
                date=datetime.date.today(),
                amount=Decimal("9.95"),
                person=self.addresses[0],
            )

        with patch("geno.documents.add_invoice", side_effect=mock_add_invoice):
            with patch("geno.mail.DocumentMailer.send_email") as mock_send_email:
                mock_send_email.side_effect = RuntimeError("SMTP connection refused")
                ret = self.send_with_templates("QR-Bill Ref")
        # 4 recipients with email fail; Harry is skipped for no email
        self.assertResultCount(ret, 0, 1, 4)
        self.assertEmailSent(0)
        # The mocked invoices were created during rendering but rolled back afterwards
        self.assertEqual(Invoice.objects.count(), 0)


class DocumentFilePersistenceTest(DocumentCreationMockMixin, GenoAdminTestCase):
    """Tests for persistent Document file storage, re-download and re-creation."""

    patch_target_fill_template = "geno.documents.fill_pod_template"
    patch_target_odt2pdf = "geno.documents.odt2pdf"

    def setUp(self):
        super().setUp()
        # Patch download and re-create functions to use mock files in tests
        fill_template_patcher = patch("geno.views.fill_pod_template")
        self.mock_fill_template_views = fill_template_patcher.start()
        self.mock_fill_template_views.side_effect = fill_template_effect
        self.addCleanup(fill_template_patcher.stop)

        odt2pdf_patcher = patch("geno.views.odt2pdf")
        self.mock_odt2pdf_views = odt2pdf_patcher.start()
        self.mock_odt2pdf_views.side_effect = odt2pdf_effect
        self.addCleanup(odt2pdf_patcher.stop)

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # Create a valid doctype for get_context_data
        cls.memberletter_doctype = DocumentType.objects.create(
            name="memberletter", description="Member Letter"
        )
        cls.memberletter_doctype.templates.add(cls.contenttemplates[1])  # "Simple"

    def test_document_file_persisted_after_mail_send(self):
        """After sending mail, created Documents have a stored file."""
        from geno.mail import DocumentMailer

        ct_statement = ContentTemplate.objects.get(name="Statement")
        self.documenttypes[0].templates.add(ct_statement)

        data = {
            "members": [],
            "action": "mail",
            "template_mail": f"template_id_{self.email_templates[0].pk}",
            "subject": "Test",
            "email_sender": "test@example.com",
            "email_copy": "bcc@example.com",
            "template_files": [f"ContentTemplate:{ct_statement.pk}"],
            "change_attribute": None,
            "change_attribute_value": "",
            "change_genattribute": None,
            "change_genattribute_value": "",
        }
        for member in self.members[0:3]:
            data["members"].append(
                {
                    "id": member.pk,
                    "member": str(member),
                    "extra_info": "",
                    "member_type": "member",
                }
            )

        mailer = DocumentMailer(dry_run=False)
        mailer.send_member_mail_process(data)

        docs = Document.objects.all()
        self.assertGreater(len(docs), 0)
        for doc in docs:
            self.assertTrue(doc.file, f"Document {doc.name} has no stored file")
            self.assertTrue(doc.file.storage.exists(doc.file.name))

    def test_download_returns_stored_file(self):
        """The download action serves the stored file without re-rendering."""
        from django.core.files.base import ContentFile

        doc = Document.objects.create(
            name="test_download.pdf",
            doctype=self.memberletter_doctype,
            template=self.contenttemplates[1],
            data='{"test": "data"}',
            content_object=self.addresses[0],
        )
        doc.file.save("test_download.pdf", ContentFile(b"PDF mock content"))

        url = f"/geno/documents/memberletter/{doc.pk}/download/"
        # Check the HTTP response -- could we get the file?
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        # Check the contents of the file
        content = b"".join(response.streaming_content)
        self.assertEqual(content, b"PDF mock content")
        self.assertEqual(
            response.headers.get("Content-Disposition"),
            'attachment; filename="test_download.pdf"',
        )

    def test_download_fallback_regenerates_legacy_document(self):
        """Legacy Documents without a stored file are regenerated on download."""
        legacy_doc = Document.objects.create(
            name="Legacy_MemberLetter.odt",
            doctype=self.memberletter_doctype,
            template=self.contenttemplates[1],
            data='{"anrede": "Liebe Anna"}',
            content_object=self.members[0],
        )
        self.assertFalse(legacy_doc.file)

        url = f"/geno/documents/memberletter/{legacy_doc.pk}/download/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        self.assertEqual(content, b"odt mock\n")

        # The generated file should now be persisted on the legacy Document
        legacy_doc.refresh_from_db()
        self.assertTrue(legacy_doc.file)
        self.assertEqual(legacy_doc.file.read(), b"odt mock\n")

    def test_recreate_creates_new_document(self):
        """Recreate action creates a new Document record with fresh data."""
        original_doc = Document.objects.create(
            name="Original_MemberLetter.odt",
            doctype=self.memberletter_doctype,
            template=self.contenttemplates[1],
            data='{"old": "data"}',
            content_object=self.members[0],
        )

        url = f"/geno/documents/memberletter/{original_doc.pk}/recreate/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        content = b"".join(response.streaming_content)
        self.assertEqual(content, b"odt mock\n")

        # A new Document should have been created with fresh context data
        self.assertEqual(Document.objects.count(), 2)
        new_doc = Document.objects.exclude(pk=original_doc.pk).get()
        self.assertNotEqual(new_doc.pk, original_doc.pk)
        self.assertNotEqual(new_doc.data, original_doc.data)
        self.assertTrue(new_doc.file, f"New document {new_doc.name} has no stored file")
        self.assertTrue(new_doc.file.storage.exists(new_doc.file.name))

        # Original document should be untouched
        original_doc.refresh_from_db()
        self.assertEqual(original_doc.data, '{"old": "data"}')
