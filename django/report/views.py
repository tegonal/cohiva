import json

from celery.result import AsyncResult
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpResponse, HttpResponseRedirect
from django.http.request import QueryDict
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.generic.detail import BaseDetailView
from django.views.generic.list import ListView

from cohiva.views.admin import CohivaAdminViewMixin
from cohiva.views.generic import ZipDownloadView

from .admin import ReportOutputAdmin
from .forms import ReportConfigForm
from .models import Report, ReportOutput
from .nk.cost import NkTotalCostContractFactor
from .nk.cost_config import CostConfig
from .nk.generator import NkReportGenerator
from .tasks import generate_nk_report, regenerate_nk_output, test_task


## Test task and querying result backend
@login_required
def test_celery(request):
    if "test_task_id" in request.session:
        res = AsyncResult(request.session["test_task_id"])
        if res.ready():
            # value = res.get()  ## Propagate exceptions
            value = res.get(propagate=False)
            del request.session["test_task_id"]
        else:
            value = "Pending..."
    else:
        # res = test.delay(True)  ## Test exception handling
        res = test_task.delay()  ## No exception
        request.session["test_task_id"] = res.id
        value = "Started NEW task!"
    return HttpResponse(
        f"res.id={res.id}<br>res.state={res.state}<br>res.failed={res.failed()}<br>res.ready={res.ready()}<br>value={value}<br>"
    )


## Test without result backend
@login_required
def test_celery_nobackend(request):
    res = test_task.delay()
    return HttpResponse(f"Test task started (without result backend).<br>res.id={res.id}")


class ReportViewMixin(CohivaAdminViewMixin):
    model_admin = None
    back_url = None  # No back button by default

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        try:
            self.report = Report.objects.get(id=kwargs["report_id"])
        except Report.DoesNotExist:
            self.report = None

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["report"] = self.report
        context["is_popup"] = True
        context["back_url"] = self.back_url
        return context


class ReportOutputView(ReportViewMixin, ListView):
    ordering = ("group", "name")

    template_name = "report/reportoutput_list.html"
    form_class = ReportConfigForm
    title = _("Report: Resultate")

    step_title = _("Liste der Resultate")
    form_action = None
    back_url = reverse_lazy("report:reportoutput-list")  # No back button on step 1
    permission_required = "report.report_read"
    last_step = True

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        if self.report:
            self.queryset = ReportOutput.objects.filter(
                report=self.report
            )  # .order_by('group','name')
            if "regenerate_output_pk" in kwargs:
                regenerate_output(request, kwargs["regenerate_output_pk"])
        else:
            self.queryset = ReportOutput.objects.none()


class ReportDeleteAllOutputView(ReportOutputView):
    def get(self, request, *args, **kwargs):
        if self.queryset.count() == 0:
            self.report.reset()
            return HttpResponseRedirect(f"/admin/report/report/{self.report.id}/change/")
        query = QueryDict(mutable=True)
        query.update(
            {
                "action": "delete_selected",
                "select_across": "1",
                "index": "0",
                "_selected_action": [],
            }
        )
        request.POST = query
        model_admin = ReportOutputAdmin(ReportOutput, admin.site)
        resp = model_admin.response_action(request, self.queryset)
        if not resp:
            return HttpResponseRedirect(f"/admin/report/report/{self.report.id}/change/")
        return resp

    def post(self, request, *args, **kwargs):
        model_admin = ReportOutputAdmin(ReportOutput, admin.site)
        resp = model_admin.response_action(request, self.queryset)
        return resp


class ReportDownloadView(ReportViewMixin, BaseDetailView):
    model = ReportOutput

    def render_to_response(self, context):
        filename = self.object.get_filename()
        if "as_attachment" not in context:
            if filename[-3:] in ("png", "jpg", "jpeg", "gif"):
                context["as_attachment"] = False
            else:
                context["as_attachment"] = True
        return FileResponse(open(filename, "rb"), as_attachment=context["as_attachment"])


class ReportDownloadAllView(ReportViewMixin, ZipDownloadView):
    def get_zipfile_name(self):
        return f"{self.report.name}.zip"

    def get_files(self):
        files = []
        for output in ReportOutput.objects.filter(report=self.report):
            if output.output_type == "text":
                files.append({"content": output.value, "archive_filename": f"{output.name}.txt"})
            else:
                files.append({"fullpath": output.get_filename(), "archive_filename": output.value})
        return files


@login_required
def generate_report(request, report_id=None, dry_run=True):
    try:
        report = Report.objects.get(pk=report_id)
    except Report.DoesNotExist:
        messages.error(request, f"Fehler: Report mit ID {report_id} nicht gefunden.")
        return HttpResponseRedirect("/admin/report/report/")
    if not settings.DEBUG and report.state != "new":
        messages.error(
            request,
            f"Fehler: Erstellung des Reports wurde bereits gestartet (state={report.state}).",
        )
        return HttpResponseRedirect(f"/admin/report/report/{report.id}/change/")
    if report.report_configuration.report_type != "NK":
        messages.error(
            request,
            f"Fehler: Erstellung von Reports des Typs '{report.report_configuration.report_type}' ist (noch) nicht unterstützt.",
        )
        return HttpResponseRedirect(f"/admin/report/report/{report.id}/change/")
    # generate_nk_report.delay_on_commit(report_id,dry_run=dry_run)
    res = generate_nk_report.delay(report_id, dry_run=dry_run)
    if not res:
        messages.error(
            request, "Fehler: Konnte Erstellung des Reports nicht starten. Läuft Celery-Worker?"
        )
        return HttpResponseRedirect(f"/admin/report/report/{report.id}/change/")
    report.task_id = res.id
    report.state = "pending"
    if dry_run:
        report.state_info = "Erstellung des Reports (Testlauf) läuft."
    else:
        report.state_info = "Erstellung des Reports läuft."
    report.save()
    messages.success(request, "Die Erstellung des Reports wurde gestartet.")
    # return HttpResponseRedirect(f'/admin/report/report/{report.id}/change/')
    return HttpResponseRedirect("/admin/report/report/")


def regenerate_output(request, report_id, output_id):
    try:
        output = ReportOutput.objects.get(pk=output_id)
    except ReportOutput.DoesNotExist:
        messages.error(request, f"Der Report-Output mit der ID {output_id} wurde nicht gefunden.")
        return HttpResponseRedirect(f"/report/output/{report_id}/")

    if output.regeneration_json:
        regeneration_data = json.loads(output.regeneration_json)
    else:
        regeneration_data = {}

    regen_type = regeneration_data.get("type")
    if regen_type == "nk_bills" and "contract_id" in regeneration_data:
        res = regenerate_nk_output.delay("contract_bill", output.report.id, regeneration_data)
    else:
        messages.error(
            request,
            f"Das erneute Erstellen von diesem Ausgabetyp wird nicht unterstützt ({output.name}).",
        )
        return HttpResponseRedirect(f"/report/output/{report_id}/")
    if not res:
        messages.error(
            request,
            f"Konnte erneute Erstellung von «{output.name}» nicht starten. Läuft Celery-Worker?",
        )
        return HttpResponseRedirect(f"/report/output/{report_id}/")
    messages.success(
        request, f"Das erneute Erstellen von «{output.name}» wurde gestartet [{res.id}]."
    )
    return HttpResponseRedirect(f"/report/output/{report_id}/")


class DownloadContractFactorTemplateView(ReportViewMixin, View):
    """Download a CSV template for contract factor input."""

    permission_required = "report.report_read"

    def get(self, request, *args, **kwargs):
        if not self.report:
            messages.error(request, "Report nicht gefunden.")
            return HttpResponseRedirect("/admin/report/report/")

        # Get cost names from report configuration
        cost_names = []
        for item in self.report.get_report_config():
            if isinstance(item.item_config, CostConfig):
                if item.item_config.cost_class == NkTotalCostContractFactor:
                    cost_names.append(item.item_config.config.get("name", "Factor"))

        if not cost_names:
            messages.error(request, "Keine Vertragsfaktor-Kosten konfiguriert.")
            return HttpResponseRedirect(f"/admin/report/report/{self.report.id}/change/")

        # Load generator state (rental units and contracts only)
        generator = NkReportGenerator(self.report, True, output_root="/tmp/")
        generator.load_rental_units()
        generator.load_contracts()
        generator.assign_rental_unit_months_to_contracts()

        # Generate CSV template
        csv_content = NkTotalCostContractFactor.generate_csv_template(generator, cost_names)

        # Return as download
        response = HttpResponse(
            csv_content.encode("utf-8-sig"), content_type="text/csv; charset=utf-8-sig"
        )
        response["Content-Disposition"] = (
            f'attachment; filename="contract_factors_{self.report.id}.csv"'
        )
        return response
