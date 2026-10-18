import datetime
import logging
import shutil
from collections import OrderedDict

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from stdnum.ch import esr

from cohiva.utils.pdf import PdfGenerator
from finance.accounting import Account, AccountingBook, AccountingManager, AccountKey
from geno.billing import add_invoice, create_qrbill, get_reference_nr, render_qrbill
from geno.models import InvoiceCategory
from geno.utils import fill_template_pod, nformat, odt2pdf
from report.nk.contract import NkContract
from report.nk.cost import NkCost
from report.nk.cost.base import NkCostValueType
from report.nk.cost.vewa import NkCostVEWACategories
from report.nk.graph import NkGraph
from report.nk.rental_unit import NkRentalUnit

logger = logging.getLogger("report.nk")


class NkBill:
    def __init__(
        self, contract: NkContract, billing_date: datetime.date, output_dir: str, dry_run=True
    ):
        self.contract = contract
        self.billing_date = billing_date
        self.invoice_date = datetime.date.today()
        self.invoice_id = None
        self.dry_run = dry_run
        self.output_dir = output_dir
        self.rental_unit_files = []
        self.has_previous_data = False
        self.create_energy_graphs = True
        self.odt_bill_template = None
        self.odt_akonto_recommendation_template = None
        self.output_pdf_filename = None
        self.akonto_recommendation_pdf_filename = None
        self.akonto_recommendation_qr_filename = None
        self.regenerate_invoice_id = None
        self.virtual_contract_account = self._get_virtual_contract_account()
        self.rental_units_data = {}

    @property
    def dry_run_tag(self):
        return "DRY-RUN: " if self.dry_run else ""

    def set_templates(self, bill_template, akonto_recommendation_template=None):
        if not bill_template:
            raise ValueError(
                _("No bill template provided. Please configure a bill template first.")
            )
        self.odt_bill_template = bill_template
        self.odt_akonto_recommendation_template = akonto_recommendation_template

    def set_output_filename(self, filename):
        self.output_pdf_filename = filename

    def create(
        self,
        costs: list[NkCost],
        total_building_costs: float,
        context: dict = None,
        previous_data: dict = None,
        section_areas: dict = None,
        period_name: str = None,
        create_energy_graphs: bool = True,
    ):
        self.costs = costs
        self.previous_data = previous_data or {}
        self.section_areas = section_areas or {}
        self.period_name = period_name
        self.create_energy_graphs = create_energy_graphs
        if self.previous_data:
            self.has_previous_data = True
        contract_context = context or {}
        self.contract.update_context(contract_context, costs)
        contract_context["bill_lines"] = []
        for ru in self.contract.rental_units:
            ru_context = contract_context | self._get_rental_unit_context(
                costs, total_building_costs, ru
            )
            self.rental_unit_files.append(self._create_rental_unit_files(ru_context, ru))
            contract_context["bill_lines"].append(self._get_bill_line(ru_context))
            if "building" not in contract_context and ru_context["building"]:
                contract_context["building"] = ru_context["building"]
        if context["total_akonto"]:
            context["bill_lines"].append(
                {
                    "date": self.billing_date.strftime("%d.%m.%Y"),
                    "text": "Abzüglich Akontozahlungen",
                    "total": nformat(context["total_akonto"] * -1),
                }
            )
        self._create_akonto_recommendation(contract_context)
        with AccountingManager() as book:
            self._do_accounting(contract_context, book)
        self._create_final_pdf(self._get_qrbill(contract_context))

    def get_regeneration_data(self):
        if self.dry_run:
            return None
        return {
            "type": "nk_bills",
            "contract_id": self.contract.id,
            "invoice_id": self.regenerate_invoice_id,
        }

    def _get_rental_unit_context(
        self, costs: list[NkCost], total_building_costs, ru: NkRentalUnit
    ) -> dict:
        context = ru.get_context()
        total_ru_costs = self.contract.get_total_costs(costs, ru)
        paid_ru_akonto = self.contract.get_paid_akonto(ru)
        context["s_chf"] = nformat(total_ru_costs)
        context["akonto_chf"] = nformat(paid_ru_akonto)
        context["diff_chf"] = nformat(total_ru_costs - float(paid_ru_akonto))
        context["costs"] = []
        for name, group in self._get_billing_groups(costs).items():
            cost_context = self._get_billing_group_context(
                name, group, ru, total_building_costs, total_ru_costs
            )
            if cost_context:
                context["costs"].append(cost_context)
        aggregated_values = {}
        for cost in costs:
            cost.update_context(ru, self.contract, context, aggregated_values)
        context["energy_consumption_data"] = self._build_energy_consumption_data(costs, ru)
        self.rental_units_data[ru.id] = {
            "total_ru_costs": total_ru_costs,
            "paid_ru_akonto": paid_ru_akonto,
            "costs": context["costs"],
            "energy_consumption_data": context["energy_consumption_data"],
        }
        return context

    def _build_energy_consumption_data(self, costs: list[NkCost], ru: NkRentalUnit):
        """Build energy consumption data for graphs, per 100 m².

        Returns a dict where each category has ``total_sect`` and ``unit``.
        If a cost category is not present in the report, both values are
        ``None`` (distinguishing "missing" from "zero").
        """
        heating_cost, warmwater_cost, electricity_cost = self._get_energy_costs(costs)
        section_area = self.section_areas.get(ru.section.id, 0) if ru.section else 0
        if section_area == 0:
            section_area = 1  # Avoid division by zero
        ru_area = ru.area if ru.area else 1  # Avoid division by zero

        data = {
            "Heizung": {"total_sect": None, "unit": None},
            "Warmwasser": {"total_sect": None, "unit": None},
            "Strom": {"total_sect": None, "unit": None},
        }

        if warmwater_cost:
            sect_ww = warmwater_cost.section_values.get(ru.section.id, {})
            sect_ww_weight = sect_ww.get(NkCostValueType.USAGE_WEIGHT, {})
            data["Warmwasser"]["total_sect"] = (
                sect_ww_weight.amount / section_area * 100
                if sect_ww_weight and sect_ww_weight.amount
                else 0
            )
            data["Warmwasser"]["unit"] = (
                warmwater_cost._get_assigned_amount(
                    NkCostValueType.USAGE_WEIGHT, self.contract, ru
                )
                / ru_area
                * 100
            )

        if heating_cost:
            sect_h = heating_cost.section_values.get(ru.section.id, {})
            sect_h_weight = sect_h.get(NkCostValueType.USAGE_WEIGHT, {})
            data["Heizung"]["total_sect"] = (
                sect_h_weight.amount / section_area * 100
                if sect_h_weight and sect_h_weight.amount
                else 0
            )
            data["Heizung"]["unit"] = (
                heating_cost._get_assigned_amount(NkCostValueType.USAGE_WEIGHT, self.contract, ru)
                / ru_area
                * 100
            )

        if electricity_cost:
            building_total_kwh = electricity_cost._building_totals.get("total", {}).get("kwh", 0)
            data["Strom"]["total_sect"] = building_total_kwh / section_area * 100
            assigned_strom = electricity_cost.get_assigned_amounts(
                electricity_cost._strom_data.get(ru.id, {}), self.contract, ru
            )
            data["Strom"]["unit"] = assigned_strom.get("kwh_total", 0) / ru_area * 100

        return data

    @staticmethod
    def _get_energy_costs(costs: list[NkCost]):
        """Find the costs needed for energy consumption graphs."""
        heating_cost = None
        warmwater_cost = None
        electricity_cost = None
        for cost in costs:
            if cost.cost_type_id == "vewa":
                if getattr(cost, "vewa_category", None) == NkCostVEWACategories.HEAT_HEATING:
                    heating_cost = cost
                elif getattr(cost, "vewa_category", None) == NkCostVEWACategories.HEAT_WATER:
                    warmwater_cost = cost
            elif cost.cost_type_id == "zev_stromallmend":
                electricity_cost = cost
        return heating_cost, warmwater_cost, electricity_cost

    def _create_rental_unit_files(self, context, ru):
        if not self.odt_bill_template:
            raise ValueError(_("No bill template set."))
        tmp_filename = fill_template_pod(self.odt_bill_template, context, output_format="odt")
        odt_file = "%s/bills/parts/%s_object_%s.odt" % (self.output_dir, self.contract, ru.id)
        ## Rename only works if on same device:
        # Either change fill_template_pod to use the final file, or use shutil.move (NOT os.rename)
        shutil.move(tmp_filename, odt_file)
        # nk.log.append("Created %s" % filename)

        graph_files = self._create_rental_unit_graphs(context, ru)

        return {"odt_file": odt_file, "graph_files": graph_files}

    def _create_rental_unit_graphs(self, context, ru):
        file_prefix = "%s/bills/graphs/%s_object_%s" % (self.output_dir, self.contract, ru.id)
        graph_files = {}

        if not self.create_energy_graphs:
            return graph_files

        graph = NkGraph(file_prefix, period_name=self.period_name)
        if self.has_previous_data:
            timeseries_files = self._create_timeseries(
                self.contract,
                ru,
                context,
                file_prefix,
            )
            if timeseries_files:
                graph_files.update(timeseries_files)
        if ru.section and ru.section.id == "wohnen":
            output_filename = graph.create_energy_consumption_graph(context)
            if output_filename:
                graph_files["energy_consumption_graph"] = output_filename
        return graph_files

    def _create_timeseries(self, contract, ru, context, file_prefix):
        if not self.previous_data:
            return None

        period_key = next(iter(self.previous_data))
        prev_data = self.previous_data[period_key]

        # Find contract in previous data
        prev_contract = None
        for c in prev_data.get("contracts", []):
            if c["id"] == contract.id:
                prev_contract = c
                break

        if not prev_contract:
            return None

        # Check if rental unit was in previous contract
        if ru.id not in prev_contract.get("rental_unit_ids", []):
            return None

        # Find costs in previous data
        prev_heating_cost = self._find_prev_cost(
            prev_data, "vewa", vewa_category=NkCostVEWACategories.HEAT_HEATING.value
        )
        prev_ww_cost = self._find_prev_cost(
            prev_data, "vewa", vewa_category=NkCostVEWACategories.HEAT_WATER.value
        )
        prev_zev_cost = self._find_prev_cost(prev_data, "zev_stromallmend")

        # Get current costs
        heating_cost, ww_cost, zev_cost = self._get_energy_costs(self.costs)

        # Determine number of months
        curr_months = (
            len(contract.rental_units[0].assigned_contract_per_month or {})
            if contract.rental_units
            else 12
        )
        prev_months = len(prev_data.get("dates", []))

        previous_period_name = period_key
        graph = NkGraph(
            file_prefix,
            period_name=self.period_name,
            previous_period_name=previous_period_name,
        )
        graph_files = {}

        # Unit timeseries
        graph_data = {
            "months_prev": prev_months,
            "months": curr_months,
        }
        if prev_zev_cost or zev_cost:
            graph_data["Strom"] = {
                "prev": self._get_prev_zev_assigned(
                    prev_zev_cost, prev_data, ru.id, contract.id, "kwh_total"
                )
                if prev_zev_cost
                else None,
                "curr": self._get_curr_zev_assigned(zev_cost, contract, ru, "kwh_total")
                if zev_cost
                else None,
            }
        if prev_ww_cost or ww_cost:
            graph_data["Warmwasser"] = {
                "prev": self._get_prev_vewa_assigned(
                    prev_ww_cost, prev_data, ru.id, contract.id, "USAGE_WEIGHT"
                )
                if prev_ww_cost
                else None,
                "curr": self._get_curr_vewa_assigned(ww_cost, contract, ru, "USAGE_WEIGHT")
                if ww_cost
                else None,
            }
        if ru.section and ru.section.id == "wohnen" and (prev_heating_cost or heating_cost):
            graph_data["Heizung"] = {
                "prev": self._get_prev_vewa_assigned(
                    prev_heating_cost, prev_data, ru.id, contract.id, "USAGE_WEIGHT"
                )
                if prev_heating_cost
                else None,
                "curr": self._get_curr_vewa_assigned(heating_cost, contract, ru, "USAGE_WEIGHT")
                if heating_cost
                else None,
            }

        context["graph_label_str"] = context.get("Euer", "Ihr")
        context["graph_title"] = "Entwicklung Energieverbrauch Mieteinheit"
        if self._has_any_timeseries_data(graph_data):
            graph.create_energy_timeseries_graph(
                graph_data, f"{file_prefix}_energy_timeseries.pdf", context
            )
            graph_files["energy_timeseries"] = f"{file_prefix}_energy_timeseries.pdf"

        # Building timeseries
        graph_data_building = {
            "months_prev": prev_months,
            "months": curr_months,
        }
        if prev_zev_cost or zev_cost:
            graph_data_building["Strom"] = {
                "prev": self._get_prev_zev_building_total(prev_zev_cost)
                if prev_zev_cost
                else None,
                "curr": self._get_curr_zev_building_total(zev_cost) if zev_cost else None,
            }
        if prev_ww_cost or ww_cost:
            graph_data_building["Warmwasser"] = {
                "prev": self._get_prev_vewa_building_total(prev_ww_cost, "USAGE_WEIGHT")
                if prev_ww_cost
                else None,
                "curr": self._get_curr_vewa_building_total(ww_cost, "USAGE_WEIGHT")
                if ww_cost
                else None,
            }
        if ru.section and ru.section.id == "wohnen" and (prev_heating_cost or heating_cost):
            graph_data_building["Heizung"] = {
                "prev": self._get_prev_vewa_building_total(prev_heating_cost, "USAGE_WEIGHT")
                if prev_heating_cost
                else None,
                "curr": self._get_curr_vewa_building_total(heating_cost, "USAGE_WEIGHT")
                if heating_cost
                else None,
            }

        context["graph_label_str"] = "Ganzes Haus"
        context["graph_title"] = "Entwicklung Energieverbrauch ganzes Haus"
        extra_text = "* Nur Fussbodenheizung (Wohnungen)"
        if self._has_any_timeseries_data(graph_data_building):
            graph.create_energy_timeseries_graph(
                graph_data_building,
                f"{file_prefix}_energy_timeseries_building.pdf",
                context,
                extra_text=extra_text,
            )
            graph_files["energy_timeseries_building"] = (
                f"{file_prefix}_energy_timeseries_building.pdf"
            )

        return graph_files

    @staticmethod
    def _has_any_timeseries_data(graph_data):
        """Check if any category in the graph data has either previous or current period data."""
        for category in ("Heizung", "Warmwasser", "Strom"):
            if category in graph_data:
                if graph_data[category].get("prev") or graph_data[category].get("curr"):
                    return True
        return False

    @staticmethod
    def _find_prev_cost(prev_data, cost_type_id, vewa_category=None):
        for cost in prev_data.get("costs", []):
            if cost.get("cost_type_id") == cost_type_id:
                if vewa_category is not None:
                    if cost.get("vewa_category") == vewa_category:
                        return cost
                else:
                    return cost
        return None

    @staticmethod
    def _get_prev_vewa_assigned(
        prev_cost, prev_data, ru_id, contract_id, value_type="USAGE_WEIGHT"
    ):
        if not prev_cost:
            return 0
        ru_values = prev_cost.get("rental_unit_values", {}).get(str(ru_id), {})
        value_data = ru_values.get(value_type, {})
        monthly_amounts = value_data.get("monthly_amounts", [])
        if not monthly_amounts:
            return value_data.get("amount", 0)
        # Find rental unit to get month assignments
        prev_ru = None
        for ru in prev_data.get("rental_units", []):
            if ru["id"] == ru_id:
                prev_ru = ru
                break
        if not prev_ru:
            return sum(monthly_amounts)
        assigned_contracts = prev_ru.get("assigned_contract_per_month", {})
        total = 0
        for idx, amount in enumerate(monthly_amounts):
            if str(idx) in assigned_contracts and assigned_contracts[str(idx)] == contract_id:
                total += amount
        return total

    @staticmethod
    def _get_prev_zev_assigned(prev_cost, prev_data, ru_id, contract_id, key="kwh_total"):
        if not prev_cost:
            return 0
        strom_data = prev_cost.get("strom_data", {}).get(str(ru_id), {})
        monthly_values = strom_data.get(key, [])
        if not monthly_values:
            return 0
        prev_ru = None
        for ru in prev_data.get("rental_units", []):
            if ru["id"] == ru_id:
                prev_ru = ru
                break
        if not prev_ru:
            return sum(monthly_values)
        assigned_contracts = prev_ru.get("assigned_contract_per_month", {})
        total = 0
        for idx, amount in enumerate(monthly_values):
            if str(idx) in assigned_contracts and assigned_contracts[str(idx)] == contract_id:
                total += amount
        return total

    @staticmethod
    def _get_prev_vewa_building_total(prev_cost, value_type="USAGE_WEIGHT"):
        if not prev_cost:
            return 0
        total_values = prev_cost.get("total_values", {})
        value_data = total_values.get(value_type, {})
        return value_data.get("amount", 0)

    @staticmethod
    def _get_prev_zev_building_total(prev_cost, key="total"):
        if not prev_cost:
            return 0
        building_totals = prev_cost.get("building_totals", {})
        total_data = building_totals.get(key, {})
        return total_data.get("kwh", 0)

    @staticmethod
    def _get_curr_vewa_assigned(cost, contract, ru, value_type="USAGE_WEIGHT"):
        if not cost:
            return 0
        return cost._get_assigned_amount(getattr(NkCostValueType, value_type), contract, ru)

    @staticmethod
    def _get_curr_zev_assigned(cost, contract, ru, key="kwh_total"):
        if not cost:
            return 0
        ru_data = cost._strom_data.get(ru.id, {})
        assigned = cost.get_assigned_amounts(ru_data, contract, ru)
        return assigned.get(key, 0)

    @staticmethod
    def _get_curr_vewa_building_total(cost, value_type="USAGE_WEIGHT"):
        if not cost:
            return 0
        return cost.total_values.get(getattr(NkCostValueType, value_type), {}).amount or 0

    @staticmethod
    def _get_curr_zev_building_total(cost, key="total"):
        if not cost:
            return 0
        return cost._building_totals.get(key, {}).get("kwh", 0)

    @staticmethod
    def _get_billing_groups(costs: list[NkCost]):
        billing_groups = OrderedDict()
        for cost in costs:
            if cost.billing_group not in billing_groups:
                billing_groups[cost.billing_group] = []
            billing_groups[cost.billing_group].append(cost)
        return billing_groups

    def _get_billing_group_context(
        self, name, group: list[NkCost], rental_unit, total_building_cost, total_ru_cost
    ):
        object_cost = 0
        building_cost = 0
        detail_items = []
        for cost in group:
            amount = cost.get_assigned_cost(self.contract, rental_unit)
            building_amount = cost.get_building_cost()
            cost_context = cost._get_context(rental_unit, self.contract)
            object_cost += amount
            building_cost += building_amount
            if cost_context.get("include_in_details"):
                detail_items.append(cost_context)
        if object_cost == 0 and building_cost == 0:
            return None
        if building_cost:
            share = "%s%%" % nformat(object_cost / building_cost * 100.0, 2)
        else:
            share = "-"
        building_cost_percent = (
            building_cost / total_building_cost * 100.0 if total_building_cost else 0
        )
        object_cost_percent = object_cost / total_ru_cost * 100.0 if total_ru_cost else 0
        return {
            "name": name,
            "chft": nformat(building_cost),
            "chf": nformat(object_cost),
            "pctt": nformat(building_cost_percent, 1),
            "pct": nformat(object_cost_percent, 1),
            "share": share,
            "detail_items": detail_items,
        }

    def _get_bill_line(self, context):
        return {
            "date": self.billing_date.strftime("%d.%m.%Y"),
            "text": f"Nebenkosten {context['rental_unit']}",
            "total": context["s_chf"],
        }

    def _create_akonto_recommendation(self, input_context):
        context = input_context.copy()
        if (
            not context["total_amount"]
            or not context["total_akonto"]
            or context["total_amount"] < 0
            or context["total_akonto"] < 0
            or context["total_amount"] / context["total_akonto"]
            <= context["akonto_threshold"] / 100
        ):
            # No recommendation needed.
            return

        if not self.odt_akonto_recommendation_template:
            # No recommendation template configured
            return

        tmp_filename = fill_template_pod(
            self.odt_akonto_recommendation_template, context, output_format="odt"
        )
        filename = "%s/bills/parts/%s_EmpfehlungAkonto.odt" % (self.output_dir, self.contract)
        ## Rename only works if on same device:
        # Either change fill_template_pod to use the final file, or use shutil.move (NOT os.rename)
        shutil.move(tmp_filename, filename)
        self.akonto_recommendation_pdf_filename = odt2pdf(filename)
        self.akonto_recommendation_qr_filename = self._get_akonto_qrbill(context)

    def _create_final_pdf(self, qr_bill_pdf):
        # Put everything together.
        # 1. Bill with QR-Code
        # 2. Detail pages per object, including plots
        # 3. Additional payment info (if applicable)

        pdfgen = PdfGenerator()
        pdfgen.append_pdf_file(qr_bill_pdf)

        for ru_files in self.rental_unit_files:
            pdfgen.append_pdf_file(
                odt2pdf(ru_files["odt_file"]),
                merge_pdfs_on_last_page=ru_files.get("graph_files", []),
                transform={"tx": 60, "ty": 560, "dy": -250, "scale": 0.7},
            )

        if self.akonto_recommendation_pdf_filename:
            pdfgen.append_pdf_file(
                self.akonto_recommendation_pdf_filename, self.akonto_recommendation_qr_filename
            )

        pdfgen.write_file(self.output_pdf_filename)

    def _get_qrbill(self, context):
        invoice_category = self._get_invoice_category()
        if self.contract.is_virtual:
            ## Virtual contract
            self.invoice_id = 8888888888
            ref_number = get_reference_nr(None, 0, self.invoice_id)
            output_filename = "NK_%s_%s.pdf" % (
                self.virtual_contract_account.name,
                self.invoice_date.strftime("%Y%m%d"),
            )
            context["contract_info"] = self.virtual_contract_account.name
        else:
            if self.dry_run:
                self.invoice_id = 9999999999

            ref_number = get_reference_nr(invoice_category, self.contract.id, self.invoice_id)
            output_filename = "Rechnung_%s_%s_%s.pdf" % (
                invoice_category.name,
                self.invoice_date.strftime("%Y%m%d"),
                esr.compact(ref_number),
            )
            context["contract_info"] = self.contract.geno_contract.get_contract_label()

        total_amount = context["total_amount"]
        if total_amount < 0:
            context["qr_amount"] = 0
            if self.contract.geno_contract and self.contract.geno_contract.bankaccount:
                context["extra_text"] = (
                    "Ohne anderslautenden Gegenbericht in den nächsten 30 Tagen, "
                    "werden wir das Guthaben von CHF %s auf das bei uns registrierte "
                    "Konto %s überweisen."
                    % (nformat(-1 * total_amount), self.contract.geno_contract.bankaccount)
                )
            else:
                context["extra_text"] = (
                    "Wir bitten %s, uns die Kontoangaben für die Rückerstattung des Guthabens "
                    "von CHF %s in den nächsten 30 Tagen mitzuteilen "
                    f"(am liebsten per Email an {settings.SERVER_EMAIL}). Vielen Dank!"
                    % (context["dich"], nformat(-1 * total_amount))
                )
        else:
            context["qr_amount"] = total_amount

        if "betreff" not in context:
            context["betreff"] = "Rechnung %s" % invoice_category.name
        context["invoice_date"] = self.invoice_date.strftime("%d.%m.%Y")
        context["invoice_duedate"] = (self.invoice_date + relativedelta(months=2)).strftime(
            "%d.%m.%Y"
        )
        context["invoice_nr"] = self.invoice_id
        context["liegenschaft"] = context.get("building")
        context["show_liegenschaft"] = True
        context["sect_rent"] = False
        context["sect_generic"] = True
        context["generic_info"] = context["bill_lines"]
        context["s_generic_total"] = nformat(total_amount)
        context["qr_extra_info"] = "Rechnung %s" % context["invoice_nr"]
        context["preview"] = self.dry_run

        (ret, mails_sent, mail_recipient) = create_qrbill(
            ref_number,
            self.contract.address,
            context,
            output_filename,
            render=True,
            dry_run=self.dry_run,
        )
        if ret:
            logger.error(
                f"Fehler beim Erzeugen der Rechnung für Vertrag {self.contract.id}: {ret}"
            )
            raise RuntimeError(
                f"Fehler beim erzeugen der Rechnung für Vertrag-ID {self.contract.id} "
                f"(Rechnung Nr. {self.invoice_id}, CHF {total_amount}): {ret}"
            )
        return "/tmp/%s" % output_filename

    def _get_akonto_qrbill(self, context):
        invoice_category = self._get_invoice_category(kind="akonto_recommendation")
        ref_number = get_reference_nr(invoice_category, self.contract.id)

        context["qr_account"] = settings.FINANCIAL_ACCOUNTS[AccountKey.DEFAULT_DEBTOR]["iban"]
        context["qr_ref_number"] = ref_number
        context["qr_amount"] = None
        context["qr_debtor"] = self.contract.address
        context["qr_extra_info"] = (
            "NK-Akontozahlung ausserordentlich, Vertrag %s" % self.contract.id
        )
        output_filename = "QR-ESR_%s_%s.pdf" % (invoice_category.name, esr.compact(ref_number))

        try:
            render_qrbill(None, context, output_filename)
        except Exception as e:
            logger.error(
                "Could not create QR-bill for NK-Akonto ausserordentlich for contract %s: %s"
                % (self.contract, e)
            )
            raise RuntimeError("Konnte QR Rechnung für Akonto ausserordentlich nicht erstellen.")
        return "/tmp/%s" % output_filename

    def _do_accounting(self, context: dict, book: AccountingBook):
        # TODO: Maybe better explicit arguments or class fields instead of context?
        billing_period_end = datetime.datetime.strptime(context["billing_period_end"], "%Y-%m-%d")
        total_akonto = context["total_akonto"]
        total_amount = context["total_amount"]
        comment = context["comment"]
        account_nk = Account.from_settings(AccountKey.NK).set_code(
            contract=self.contract.geno_contract
        )
        account_nk_receivables = Account.from_settings(AccountKey.NK_RECEIVABLES).set_code(
            contract=self.contract.geno_contract
        )
        if total_akonto:
            ## Transaction: Forderungen>Nebenkosten [1103] -> Passive Abgrenzung>NK-Akonto [2301]
            book.add_transaction(
                total_akonto,
                account_nk,
                account_nk_receivables,
                billing_period_end.date(),
                f"NK-Abrechnung Verrechnung Akontozahlungen {self.contract.geno_contract}",
                autosave=False,
            )
            logger.info(
                "%sAdded transaction: Verrechnung Akontozahlung for contract id %s)."
                % (self.dry_run_tag, self.contract.id)
            )

        if not total_amount:
            return

        if self.contract.geno_contract:
            ## Create invoice for difference (Forderungen>Nebenkosten [1103] -> Forderungen>Mieter [1102])
            ## This will save the book, including the transaction above.
            try:
                invoice_category = self._get_invoice_category()
                invoice = add_invoice(
                    None,
                    invoice_category,
                    invoice_category.name,
                    self.invoice_date,
                    total_amount,
                    book=book,
                    contract=self.contract.geno_contract,
                    dry_run=self.dry_run,
                    comment=comment,
                )
            except Exception as e:
                logger.error(
                    "Could not create invoice for contract id %s: %s" % (self.contract.id, e)
                )
                raise RuntimeError(
                    f"Konnte Rechnung-Objekt für Vertrag ID {self.contract.id} nicht erzeugen."
                )
            logger.info(
                "%sAdded invoice %s for contract id %s: invoice id %s"
                % (
                    self.dry_run_tag,
                    invoice_category,
                    self.contract.id,
                    invoice.id if invoice else "None",
                )
            )
            if not self.dry_run:
                self.invoice_id = invoice.id
        else:
            # Virtual contract: Just do accounting, no invoice
            description = f"NK-Abrechnung {self.virtual_contract_account.name}"
            book.add_transaction(
                context["total_amount"],
                self.virtual_contract_account,
                account_nk_receivables,
                billing_period_end.date(),
                description,
                autosave=not self.dry_run,
            )
            logger.info(
                "%sAdded transaction: %s for virtual contract '%s')."
                % (self.dry_run_tag, description, self.virtual_contract_account.name)
            )

    @staticmethod
    def _get_invoice_category(kind="default") -> InvoiceCategory:
        name = "Nebenkostenabrechnung"
        reference_id = 12
        if kind == "akonto_recommendation":
            name = "Nebenkosten Akonto ausserordentlich"
            reference_id = 13
        try:
            return InvoiceCategory.objects.get(reference_id=reference_id)
        except InvoiceCategory.DoesNotExist:
            raise ValueError(
                _("No invoice category with reference id {reference_id} ({name}) found.").format(
                    reference_id=reference_id, name=name
                )
            )

    def _get_virtual_contract_account(self):
        if not self.contract.is_virtual:
            return None
        # Virtual contracts: Just do accounting, no invoice
        # Examples: (account numbers are configured in VirtualContract)
        #      - Aufwand Gästezimmer [6700]
        #      - Aufwand Sitzungszimmer [6720]
        #      - Geschäftsstelle -> Büromiete [6500]
        #      - Allgemein -> Nicht verteilbare NK [4581]
        #      - Leerstand -> NK Leerstand [4582]
        account = self.contract.account
        if account and self.contract.geno_contract:
            account.set_code(contract=self.contract.geno_contract)
        elif account and self.contract.rental_units and self.contract.rental_units[0].building:
            account.set_code(building=self.contract.rental_units[0].building)
        return account

    def to_json(self):
        return {
            "contract_id": self.contract.id,
            "billing_date": self.billing_date.isoformat() if self.billing_date else None,
            "invoice_date": self.invoice_date.isoformat() if self.invoice_date else None,
            "invoice_id": self.invoice_id,
            "dry_run": self.dry_run,
            "output_dir": self.output_dir,
            "rental_unit_files": self.rental_unit_files,
            "has_previous_data": self.has_previous_data,
            "odt_bill_template": self.odt_bill_template,
            "odt_akonto_recommendation_template": self.odt_akonto_recommendation_template,
            "output_pdf_filename": self.output_pdf_filename,
            "akonto_recommendation_pdf_filename": self.akonto_recommendation_pdf_filename,
            "akonto_recommendation_qr_filename": self.akonto_recommendation_qr_filename,
            "regenerate_invoice_id": self.regenerate_invoice_id,
            "rental_units_data": self.rental_units_data,
        }
