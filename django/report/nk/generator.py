import datetime
import json
import os
import shutil
from copy import deepcopy
from pathlib import Path

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from geno.models import (
    Contract,
    Invoice,
    MonthlyWeights,
    RentalUnit,
    RentalUnitSectionWeights,
    VirtualContract,
)
from geno.utils import nformat
from report.generator import ReportGenerator
from report.models import Report, ReportOutput
from report.nk.bill import NkBill
from report.nk.contract import NkContract
from report.nk.cost import NkCost
from report.nk.cost_config import BaseSettingsConfig, CostConfig
from report.nk.export_csv import ExportCSV
from report.nk.rental_unit import NkRentalUnit, NkVirtualRentalUnitId
from report.nk.section import NK_DEFAULT_SECTIONS

# Section weights that were hard-coded. Now the weights are loaded from
# RentalUNitSectionWeights
# NK_SECTION_WEIGHTS = {
#     "default": {"Allgemein": 1.0, "Wohnen": 1.0, "Gewerbe": 1.0, "Lager": 1.0},
#     #'ohne_lager': {'Allgemein': 1.0, 'Wohnen': 1.0, 'Gewerbe': 1.0, 'Lager': 0.0},
#     "nur_wohnen": {"Allgemein": 0.0, "Wohnen": 1.0, "Gewerbe": 0.0, "Lager": 0.0},
#     "radiatoren": {"Allgemein": 0.0, "Wohnen": 0.01, "Gewerbe": 1.0, "Lager": 0.0},
#     "lueftung": {
#         "Allgemein": 0.0,
#         "Wohnen": 0.35,
#         "Gewerbe": 0.55,
#         "Lager": 0.1,
#     },  ## Abschätzung aus Luftmenge, Betriebszeiten, Temperatur
#     "wasser_allgemein": {"Allgemein": 0.0, "Wohnen": 1.0, "Gewerbe": 0.5, "Lager": 0.5},
#     #'allgemeinstrom': {'Allgemein': 0.0, 'Wohnen': 1.0, 'Gewerbe': 1.0, 'Lager': 1.0},
#     "reinigung": {"Allgemein": 0.0, "Wohnen": 0.7, "Gewerbe": 1.0, "Lager": 1.0},
# }

# Monthly weights that were hard-coded. Now the weights are loaded from
# MonthlyWeights
# Dict key is the month number (1 = Jan, ..., 12 = Dec)
# NK_MONTHLY_WEIGHTS = {
#     "default": {
#         1: 1,
#         2: 1,
#         3: 1,
#         4: 1,
#         5: 1,
#         6: 1,
#         7: 1,
#         8: 1,
#         9: 1,
#         10: 1,
#         11: 1,
#         12: 1,
#     },
#     "heizgradtage_mit_ww": {
#         1: 13.6,
#         2: 12.1,
#         3: 11.5,
#         4: 9.3,
#         5: 5.6,
#         6: 3.7,
#         7: 3.7,
#         8: 3.6,
#         9: 3.7,
#         10: 9.5,
#         11: 10.7,
#         12: 13.0,
#     },
#     "heizgradtage_ohne_ww": {
#         1: 17.5,
#         2: 14.5,
#         3: 13.5,
#         4: 9.5,
#         5: 3.5,
#         6: 0,
#         7: 0,
#         8: 0,
#         9: 1.0,
#         10: 10.0,
#         11: 13.5,
#         12: 17.0,
#     },
# }


class NkReportGenerator(ReportGenerator):
    # default_settings = {
    #    "Ausgabe:Plots": False,
    #    "Ausgabe:QR-Rechnungen": False,
    #    "Strom:Korrekturen": {},
    #    "Strom:Tarif:Korrekturen": {},
    #    "Liegenschaften": [],
    # }

    EXPORT_VERSION = 1

    def __init__(self, report, dry_run, output_root, *args, **kwargs):
        super().__init__(report, *args, **kwargs)
        # self.settings = deepcopy(self.default_settings)
        # self.settings.update(self.get_base_settings())
        self.settings = self.get_base_settings()

        self.start_year = self._get_settings_int("Startjahr")
        self.start_month = self._get_settings_int("Startmonat", 7)
        self.num_months = self._get_settings_int("Anzahl Monate", 12)
        self.num_months_passed = 0
        self.period_start_index = 0
        self.dry_run = dry_run

        self.dates: list[dict[str, datetime.date]] = self.init_dates()

        self.costs: list[NkCost] = []
        self.rental_units: list[NkRentalUnit] = []
        self.sections = self._init_sections()
        self.building = None
        self.contracts: list[NkContract] = []

        self.object_messung = {}
        self.object_weights = [
            "area",
            "messung_warmwasser",
            "area_warmwasser",
            "min_occupancy",
            "messung_heizung",
            "volume",
            "messung_wasser",
        ]
        self.totals = {}

        self.previous_data = {}

        self.strom_total = {
            "solar_eigen": {"kwh": 12 * [0], "chf": 12 * [0]},
            "solar_speicher": {"kwh": 12 * [0], "chf": 12 * [0]},
            "solar_einkauf": {"kwh": 12 * [0], "chf": 12 * [0]},
            "ew_hoch": {"kwh": 12 * [0], "chf": 12 * [0]},
            "ew_nieder": {"kwh": 12 * [0], "chf": 12 * [0]},
            "korrektur": {"kwh": 12 * [0], "chf": 12 * [0]},
            "total": {"kwh": 12 * [0], "chf": 12 * [0]},
            "total_netz": {"kwh": 12 * [0], "chf": 12 * [0]},
            "total_sect": {},
        }

        # self.admin_fee_factor = float(self.config["Verwaltungsaufwand:Faktor"]) / 100.0

        self.section_weights = self._load_section_weights()
        self.monthly_weights = self._load_monthly_weights()

        # self.virtual_contracts = {
        #    "-1": "Gästezimmer",
        #    "-2": "Sitzungszimmer",
        #    "-3": "Geschäftsstelle",
        #    "-4": "Holliger",
        #    "-5": "Allgemein",
        #    "-6": "Leerstand",
        # }

        # self.virtual_contracts_map = {
        #     "003": "-1",
        #     "410": "-1",
        #     "509": "-1",
        #     "9907": "-2",
        #     "9909": "-2",
        #     "9912": "-2",
        #     "9932": "-3",
        #     "9931": "-4",
        #     "9728": "-4",
        #     "9729": "-4",
        #     "604": "-5",  # Dachküche
        #     "9913": "-5",  # Teeküche
        # }

        # self.categories = OrderedDict()
        # self.categories["hauswart"] = {"i": 0, "label": "Hauswart/Reinigung/Kehricht/Serviceabos"}
        # self.categories["waerme_wasser_grund"] = {
        #     "i": 1,
        #     "label": "Heizung/Warmwasser/Wasser/Abwasser allg.",
        # }
        # self.categories["strom_allgemein"] = {"i": 2, "label": "Allgemeinstrom"}
        # self.categories["waerme_wasser_verbrauch"] = {
        #     "i": 3,
        #     "label": "Heizung/Warmwasser/Wasser/Abwasser indiv. Verbrauch",
        # }
        # self.categories["strom"] = {"i": 4, "label": "Strom indiv. Verbrauch"}
        # self.categories["internet"] = {"i": 5, "label": "Internet/WLAN"}
        # self.categories["verwaltung"] = {"i": 6, "label": "Verwaltungsaufwand"}

        ## Logging
        self.log = []

        ## Options
        self.output_object_data = True  ## Save intermediate data and plots based on rental units?
        self.save_json_data = True  ## Save data to json file
        self.create_bill_documents = self.settings.get("Ausgabe:QR-Rechnungen", True)
        self.create_overview_plots = self.settings.get("Ausgabe:Plots", False)
        self.limit_bills_to_contract_ids = list(
            map(int, self.settings.get("Ausgabe:LimitiereVertragsIDs", []))
        )
        self.output_dir = "/tmp/nk_output"  ## Temporary files

        self.init_output(output_root)
        self.init_costs()

    def get_base_settings(self):
        for conf in self.config:
            if isinstance(conf.item_config, BaseSettingsConfig):
                return conf.item_config.config
        return {}

    def init_output(self, output_root):
        ## Output dir
        self.root = output_root + f"/report/{self.report.id}"
        if not os.path.exists(self.root):
            os.makedirs(self.root)
        self._output_files = []

        ## Text outputs
        self._output_text = {}

        ## Temp. output
        self.output_dir = self.root + "/tmp"
        output_subdirs = ["/plots", "/bills/graphs", "/bills/parts"]
        for subdir in output_subdirs:
            odir = "%s/%s" % (self.output_dir, subdir)
            if not os.path.exists(odir):
                os.makedirs(odir)

    def init_costs(self):
        self.set_costs_defaults()
        # self.set_costs_from_config()

    def generate(self):
        self.load_rental_units()
        self.load_contracts()
        self.load_costs()
        self.split_costs_by_objects()
        self.update_costs()

        if self.output_object_data:
            self.export_object_output()

        if self.create_overview_plots:
            self.generate_overview_plots()

        self.assign_rental_unit_months_to_contracts()
        self.export_contract_output()

        self.load_previous_data()
        if self.create_bill_documents:
            self.create_bills()
        self.finalize_output()

    def regenerate_bill(self, report: Report, contract_id: int | str):
        self.load_previous_data()
        self.load_saved_data()
        # self.active_contracts = [str(contract_id)]

        invoice_id = None
        if int(contract_id) >= 0:
            ## Find invoice id
            invoice_category = NkBill.get_invoice_category()
            invoice_comment = f"NK {self.period_string}"
            for invoice in (
                Invoice.objects.filter(contract__id=contract_id)
                .filter(invoice_type="Invoice")
                .filter(invoice_category=invoice_category)
                .filter(active=True)
                .order_by("-date")
            ):
                if invoice.comment.startswith(invoice_comment):
                    invoice_id = invoice.id
                    break
            if not invoice_id:
                self.log.append(
                    f"Could not find corresponding invoice for contract {contract_id}!"
                )
        if invoice_id or int(contract_id) < 0:
            total_building_costs = self.get_cost_sum()
            contract = self.get_contract_by_id(contract_id)
            self.create_bill(contract, total_building_costs, regenerate_invoice_id=invoice_id)
            self.update_report_output()
        self.delete_temp_files()
        self.log.append(f"Bill regenerated {contract_id}/{invoice_id}")
        print("\n".join(self.log))
        return "OK"

    def create_bills(self, regenerate_invoice_id: int | None = None):
        total_building_costs = self.get_cost_sum()
        for contract in self.contracts:
            if (
                self.limit_bills_to_contract_ids
                and contract.id not in self.limit_bills_to_contract_ids
            ):
                self.log.append(f"Überspringe Vertrag mit ID {contract.id} gemäss Konfiguration.")
                continue
            if not contract.rental_units:
                self.log.append(f"Überspringe Vertrag ohne Mietobjekte mit ID {contract.id}.")
                continue
            self.create_bill(contract, total_building_costs)

    def create_bill(
        self,
        contract: NkContract,
        total_building_costs: float,
        regenerate_invoice_id: int | None = None,
    ):
        bill = NkBill(
            contract,
            self.period_end,
            self.num_months,
            self.output_dir,
            self.dry_run,
            regenerate_invoice_id=regenerate_invoice_id,
        )
        bill.set_templates(
            self.settings.get("Vorlage:Abrechnung"),
            self.settings.get("Vorlage:EmpfehlungAkonto"),
        )
        filename = f"Nebenkosten-{contract.get_ru_list_string()}-{contract}.pdf"
        bill.set_output_filename(
            self.register_output_filename(
                f"bills/{filename}",
                filename,
                "Abrechnungen",
                regeneration_data=bill.get_regeneration_data(),
            )
        )
        try:
            bill.create(
                self.costs,
                total_building_costs,
                self.num_months,
                self.get_context(),
                previous_data=self.previous_data,
                period_name=self.period_name,
                create_energy_graphs=bool(self.settings.get("Ausgabe:Energieverbrauch", True)),
            )
            self.log.append(
                "Did accounting on server and got QR-Bill: %s" % bill.output_pdf_filename
            )
            contract.bill = bill
        except Exception as e:
            self.log.append(
                "Konnte Abrechnung für Vertrag %s nicht erstellen: %s: %s"
                % (contract, e.__class__.__name__, e)
            )
            raise RuntimeError(
                f"Konnte QR-Rechnung/Buchungen nicht erzeugen.\n\n{self.get_log_tail(5)}"
            )

    def generate_overview_plots(self):
        print("TODO: Call NkOverviewGraph.create_plots(self)")

    def get_context(self):
        billing_period = (
            f"{self.period_start.strftime('%d.%m.%Y')} – {self.period_end.strftime('%d.%m.%Y')}"
        )
        return {
            "betreff": f"Nebenkostenabrechnung {billing_period}",
            "billing_period": billing_period,
            "billing_period_start": self.period_start.strftime("%Y-%m-%d"),
            "billing_period_end": self.period_end.strftime("%Y-%m-%d"),
            "s_chft": nformat(self.get_cost_sum()),  # sum of total costs
            "num_months": self.num_months,
            "num_months_passed": self.num_months_passed,
        }

    def get_cost_sum(self, section=None, ru=None) -> float:
        if section and ru:
            raise ValueError("section and ru cannot be specified at the same time")
        ret = 0
        for cost in self.costs:
            if ru:
                ret += cost.get_rental_unit_cost(ru)
            elif section:
                ret += cost.get_section_cost(section)
            else:
                ret += cost.get_building_cost()
        return ret

    def finalize_output(self):
        if self.save_json_data:
            self.export_json_data()
        self.text_output("Log", "Rohdaten", "\n".join(self.log))
        self.add_output_to_report()
        # self.delete_temp_files()

    def get_status_message(self):
        warnings = self.get_warnings()
        if warnings:
            return "Nebenkostenabrechung mit WARNUNGEN erstellt:\n\n" + "\n".join(warnings)
        else:
            return "Nebenkostenabrechnung erstellt"

    def load_rental_units(self):
        self._init_virtual_rental_units()
        building_ids = self.report.report_configuration.buildings.values_list("id", flat=True)
        units = (
            RentalUnit.objects.filter(active=True)
            .filter(building__in=building_ids)
            .order_by("name")
        )
        buildings_check = units.order_by("building").values_list("building", flat=True).distinct()
        if buildings_check.count() != 1:
            raise RuntimeError(
                "Die Nebenkostenabrechung benötigt derzeit genau eine Liegenschaft."
            )
        self.building = units.first().building
        for unit in units:
            try:
                nk_rental_unit = NkRentalUnit.from_rental_unit(unit, self)
                self.rental_units.append(nk_rental_unit)
                nk_rental_unit.section.assign_rental_unit(nk_rental_unit)
            except ValueError as e:
                self.log.append(
                    f'WARNUNG: Ignoriere Objekt "{unit.name}" wegen fehlenden Daten: {e}'
                )
                self.add_warning(f"Ignoriere Objekt wegen fehlenden Daten: {e}", unit.name)
        self._update_virtual_rental_units(self.building)

    def _init_virtual_rental_units(self):
        self.rental_units.extend(
            [
                # "Virtual" rental unit to collect "Allgemeinkosten"
                NkRentalUnit(
                    id=NkVirtualRentalUnitId.COMMON,
                    name="allg",
                    is_virtual=True,
                    section=self.get_section_by_id("allgemein"),
                ),
                # "Virtual" rental unit to collect "Pauschale NK"
                NkRentalUnit(
                    id=NkVirtualRentalUnitId.NK_FLAT,
                    name="pauschal",
                    is_virtual=True,
                    section=self.get_section_by_id("lager"),
                ),
                # "Virtual" rental unit to collect "Pauschale Strom"
                NkRentalUnit(
                    id=NkVirtualRentalUnitId.ELECTRICITY_FLAT,
                    name="strom_pauschal",
                    is_virtual=True,
                    section=self.get_section_by_id("lager"),
                ),
            ]
        )

    def _update_virtual_rental_units(self, building):
        total_nk_pauschal = 0
        total_strom_pauschal = 0
        for ru in self.rental_units:
            if not ru.is_virtual and ru.nk_pauschal:
                total_nk_pauschal += ru.nk_pauschal
            if not ru.is_virtual and ru.strom_pauschal:
                total_strom_pauschal += ru.strom_pauschal
            if not ru.building:
                ru.building = building
        # Add NK/Strom pauschal to corresponding virtual rental unit
        self.get_rental_unit_by_id(-2).nk_pauschal = total_nk_pauschal
        self.get_rental_unit_by_id(-3).strom_pauschal = total_strom_pauschal
        # self.get_rental_unit_by_id(-2).akonto = total_nk_pauschal
        # self.get_rental_unit_by_id(-3).akonto = total_strom_pauschal

    def load_contracts(self):
        date_overlap = Q(date__lte=self.period_end) & (
            Q(date_end__isnull=True) | Q(date_end__gte=self.period_start)
        )
        billing_date_overlap = Q(billing_date_start__lte=self.period_end) & (
            Q(billing_date_end__isnull=True) | Q(billing_date_end__gte=self.period_start)
        )
        contracts = (
            Contract.objects.filter(state__in=("unterzeichnet", "gekuendigt"))
            .filter(main_contract=None)
            .filter(date_overlap | billing_date_overlap)
            .filter(rental_units__building=self.building)
        )
        for contract in contracts:
            try:
                obj = NkContract.from_contract(contract, self.period_start, self.period_end)
                self.contracts.append(obj)
                for ru in contract.rental_units.all():
                    if contract.billing_contract:
                        ## Contract is linked to a billing contract, so add the billing contract
                        ## to the rental unit
                        self.get_rental_unit_by_id(ru.id).add_contract_id(
                            contract.billing_contract.id
                        )
                    else:
                        self.get_rental_unit_by_id(ru.id).add_contract_id(contract.id)
            except ValueError as e:
                self.log.append(
                    f'WARNUNG: Ignoriere Vertrag "{contract.id}" wegen fehlenden Daten: {e}'
                )
                self.add_warning(f"Ignoriere Vertrag wegen fehlenden Daten: {e}", contract)
        # Also add rental units to contracts (for easier access when creating bills)
        # for ru in self.rental_units:
        #    for contract_id in ru.get_contract_ids():
        #        self.get_contract_by_id(contract_id).add_rental_unit(ru)
        self._load_virtual_contracts()

    def _load_virtual_contracts(self):
        for virtual_contract in VirtualContract.objects.filter(active=True):
            id = -1 * virtual_contract.id
            contract = NkContract(
                id=id,
                name=virtual_contract.name,
                is_virtual=True,
                date_start=self.period_start,
                date_end=self.period_end,
                account=virtual_contract.get_account(),
            )
            self.contracts.append(contract)

    def assign_rental_unit_months_to_contracts(self):
        for ru in self.rental_units:
            if ru.is_virtual:
                continue
            for idx, date in enumerate(self.dates):
                active_contract = self._get_active_contract(ru, date["start"])
                if not active_contract:
                    ## Assign to a virtual contract
                    active_contract = self._get_virtual_contract(ru)
                ru.assign_month_to_contract(idx, active_contract, date)

    def _get_active_contract(self, rental_unit: NkRentalUnit, date: datetime.date):
        active_contract = None
        for contract_id in rental_unit.get_contract_ids():
            contract = self.get_contract_by_id(contract_id)
            if not contract.is_virtual and contract.is_active_on(date):
                if active_contract:
                    raise ValueError(
                        f"Multiple active contracts on {date}: {active_contract} and {contract}"
                    )
                active_contract = contract
        return active_contract

    def _get_virtual_contract(self, ru):
        if ru.virtual_contract_id:
            return self.get_contract_by_id(ru.virtual_contract_id)
        elif ru.is_allgemein:
            return self.get_virtual_contract_by_name("Allgemein")
        else:
            return self.get_virtual_contract_by_name("Leerstand")

    @staticmethod
    def _load_section_weights():
        return NkReportGenerator._convert_to_float(
            RentalUnitSectionWeights.get_dict()
        )  # NK_SECTION_WEIGHTS

    @staticmethod
    def _load_monthly_weights():
        return NkReportGenerator._convert_to_float(
            MonthlyWeights.get_dict()
        )  # return NK_MONTHLY_WEIGHTS

    @staticmethod
    def _convert_to_float(data):
        if isinstance(data, dict):
            return {k: NkReportGenerator._convert_to_float(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [NkReportGenerator._convert_to_float(v) for v in data]
        else:
            try:
                return float(data)
            except (ValueError, TypeError):
                return data

    def load_costs(self):
        """Create cost objects from report config and load input data"""
        for conf in self.config:
            if isinstance(conf.item_config, CostConfig):
                cost_obj = conf.item_config.cost_class(self, conf.item_config.config)
                self.costs.append(cost_obj)
        # pprint(self.costs)
        for cost in self.costs:
            cost.load_input_data()

    def update_costs(self):
        """Update costs AFTER calculation/splitting (e.g., to add the admin fee)"""
        for cost in self.costs:
            cost.update()

    def split_costs_by_objects(self):
        for cost in self.costs:
            cost.split_costs()

    def export_object_output(self):
        """Export calculated data with splits among rental units (before assigning costs to contracts)"""
        exporter = ExportCSV(self)
        exporter.export()
        self.log.append("Output is in %s" % exporter.filename)

    def export_contract_output(self):
        """Do logging and export data related to contracts (after assigning costs to contracts)"""
        for contract in self.contracts:
            if (
                (contract.akonto_paid or contract.akonto_nominal)
                and contract.akonto_paid != contract.akonto_nominal
                and not contract.is_virtual
            ):
                msg = (
                    f"Vertrag {contract}: Effektiv in Rechnung gestelltes NK-Akonto stimmt "
                    "nicht mit der nominellen Akontosumme der Mietobjekte überein: "
                    f"{contract.akonto_paid} vs. {contract.akonto_nominal}."
                )
                self.log.append(
                    msg + " Die Akonto beträge der Mietobjekte werden ensprechend skaliert."
                )
                self.add_warning(msg, contract)

    def set_costs_defaults(self):
        defaults = {
            "category": "hauswart",
            "time_period": "yearly",
            "amount": None,
            "object_weights": "area",
        }
        for cost in self.costs:
            for name, value in defaults.items():
                if name not in cost:
                    cost[name] = value
            cost["monthly_weights"] = cost.get_default_monthly_weights_key()
            cost["section_weights"] = cost.get_default_section_weights_key()
            cost["cost_split"] = {"total": {}, "sections": {}, "objects": {}}

    def delete_temp_files(self):
        try:
            shutil.rmtree(self.output_dir)
        except Exception:
            self.add_warning("Konnte temporäre Dateien nicht löschen", self.output_dir)

    def text_output(self, name, group, text):
        if name not in self._output_text:
            self._output_text[name] = {"group": group, "lines": [text]}
        else:
            self._output_text[name]["lines"].append(text)

    def register_output_filename(self, filename, name, group, regeneration_data=None):
        temp_out_file = f"{self.output_dir}/{filename}"
        if any(f.get("temp_file") == temp_out_file for f in self._output_files):
            raise KeyError(
                f"There is already an output file registered with that name: {filename}"
            )
        self._output_files.append(
            {
                "temp_file": temp_out_file,
                "name": name,
                "group": group,
                "regeneration_data": regeneration_data,
            }
        )
        return temp_out_file

    @classmethod
    def get_group_name(cls, group):
        group_prefix = {
            "Übersicht": "A",
            "Manuelle Weiterverrechnung": "B",
            "Abrechnungen": "C",
            "Rohdaten": "D",
        }
        prefix = group_prefix.get(group)
        if prefix:
            return f"[{prefix}] {group}"
        return group

    def add_output_to_report(self):
        self.add_output_files_to_report()
        self.add_output_texts_to_report()

    def add_output_files_to_report(self, update=False):
        for outfile in self._output_files:
            path = Path(outfile["temp_file"])
            filename = path.name
            ext = path.suffix[1:]  # Remove the period, e.g. ".csv" -> "csv"
            if outfile["temp_file"].startswith(self.output_dir):
                ## Move temporary file
                shutil.move(outfile["temp_file"], f"{self.root}/{filename}")
            else:
                raise ValueError(f"Output file with invalid path: {outfile['temp_file']}")
            output = None
            if update:
                self.log.append(f"Updating output file {filename}.")
                try:
                    output = ReportOutput.objects.get(name=outfile["name"], report=self.report)
                except ReportOutput.DoesNotExist:
                    self.log.append("No ReportOutput object to update found!.")
            if not output:
                output = ReportOutput(
                    name=outfile["name"],
                    group=self.get_group_name(outfile["group"]),
                    report=self.report,
                    output_type=ext,
                )
            output.value = filename
            if outfile["regeneration_data"]:
                output.regeneration_json = json.dumps(outfile["regeneration_data"])
            output.save()

    def add_output_texts_to_report(self):
        for name, text in self._output_text.items():
            output = ReportOutput(
                name=name,
                group=self.get_group_name(text["group"]),
                report=self.report,
                output_type="text",
                value="\n".join(text["lines"]),
            )
            output.save()

    def update_report_output(self):
        self.add_output_files_to_report(update=True)

    def init_dates(self):
        dates = []
        for m in range(self.num_months):
            month = self.start_month + m
            if month > 12:
                year = self.start_year + 1
                month -= 12
            else:
                year = self.start_year
            start_date = datetime.datetime(year, month, 1)
            if start_date < datetime.datetime.now():
                self.num_months_passed += 1

            next_month = month + 1
            if next_month > 12:
                next_month_year = year + 1
                next_month -= 12
            else:
                next_month_year = year
            end_date = datetime.datetime(next_month_year, next_month, 1) + datetime.timedelta(
                days=-1
            )

            dates.append({"start": start_date.date(), "end": end_date.date()})
        return dates

    def _init_sections(self):
        return deepcopy(NK_DEFAULT_SECTIONS)

    @property
    def period_start(self):
        return self.dates[0]["start"]

    @property
    def period_end(self):
        return self.dates[-1]["end"]

    @property
    def period_name(self):
        first_year = self.period_start.year
        last_year = self.period_end.year
        if first_year == last_year:
            return f"{first_year}"
        return f"{first_year}-{last_year}"

    @property
    def period_string(self):
        return "%s-%s" % (
            self.period_start.strftime("%d.%m.%Y"),
            self.period_end.strftime("%d.%m.%Y"),
        )

    def get_contract_by_id(self, contract_id: int | str):
        for contract in self.contracts:
            if contract.id == int(contract_id):
                return contract
        raise ValueError(f"Contract with id {contract_id} not found")

    def get_virtual_contract_by_name(self, name: str):
        for contract in self.contracts:
            if contract.is_virtual and contract.name == name:
                return contract
        raise ValueError(f"Virtual contract with name {name} not found")

    def get_rental_unit_by_id(self, ru_id):
        for unit in self.rental_units:
            if unit.id == ru_id:
                return unit
        raise ValueError(f"Rental unit with id {ru_id} not found")

    def get_rental_unit_by_name(self, name):
        for unit in self.rental_units:
            if unit.name == name:
                return unit
        ## Handle old names
        if name == "0000":
            self.add_warning("Alter Objektcode '0000' sollte in 'allg' umbenannt werden", name)
            return self.get_rental_unit_by_name("allg")
        if name == "9998":
            self.add_warning("Alter Objektcode '9998' sollte in 'pauschal' umbenannt werden", name)
            return self.get_rental_unit_by_name("pauschal")
        if name == "9999":
            self.add_warning(
                "Alter Objektcode '9999' sollte in 'strom_pauschal' umbenannt werden", name
            )
            return self.get_rental_unit_by_name("strom_pauschal")
        raise ValueError(f"Rental unit {name} not found.")

    def get_section_by_id(self, section_id: str):
        for section in self.sections:
            if section.id == section_id:
                return section
        return None

    def to_json(self):
        return {
            "version": self.EXPORT_VERSION,
            "created_at": timezone.localtime(timezone.now()).isoformat(),
            "report_name": self.report.name,
            "report_id": self.report.id,
            "task_id": str(self.report.task_id),
            "base_url": settings.BASE_URL,
            "start_year": self.start_year,
            "start_month": self.start_month,
            "num_months": self.num_months,
            "dates": [
                {"start": d["start"].isoformat(), "end": d["end"].isoformat()} for d in self.dates
            ],
            "costs": [cost.to_json() for cost in self.costs],
            "rental_units": [ru.to_json() for ru in self.rental_units],
            "building": (
                {"id": self.building.id, "name": self.building.name} if self.building else None
            ),
            "contracts": [contract.to_json() for contract in self.contracts],
            "sections": [section.to_json() for section in self.sections],
            "monthly_weights": self.monthly_weights,
            "section_weights": self.section_weights,
            "period_name": self.period_name,
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "period_string": self.period_string,
        }

    def load_from_json(self, data):
        """Restore generator state from JSON data produced by to_json()."""

        def _parse_date(value):
            if value:
                return datetime.date.fromisoformat(value)
            return None

        # Simple scalar fields
        self.start_year = data.get("start_year", self.start_year)
        self.start_month = data.get("start_month", self.start_month)
        self.num_months = data.get("num_months", self.num_months)
        self.monthly_weights = data.get("monthly_weights", self.monthly_weights)
        self.section_weights = data.get("section_weights", self.section_weights)

        # Dates
        self.dates = []
        for d in data.get("dates", []):
            self.dates.append({"start": _parse_date(d.get("start")), "end": _parse_date(d.get("end"))})

        # Update num_months_passed based on loaded dates
        self.num_months_passed = 0
        for d in self.dates:
            if d["start"] < datetime.date.today():
                self.num_months_passed += 1

        # Sections
        self.sections = []
        for section_data in data.get("sections", []):
            self.sections.append(NkSection.from_json(section_data))

        # Rental units (Pass 1: create objects, resolve sections)
        self.rental_units = []
        for ru_data in data.get("rental_units", []):
            self.rental_units.append(NkRentalUnit.from_json(ru_data, sections=self.sections))

        # Costs
        self.costs = []
        for cost_data in data.get("costs", []):
            self.costs.append(NkCost.from_json(self, cost_data))

        # Contracts (Pass 1: create objects)
        self.contracts = []
        for contract_data in data.get("contracts", []):
            self.contracts.append(NkContract.from_json(contract_data))

        # Building
        building_data = data.get("building")
        if building_data and building_data.get("id"):
            try:
                self.building = Building.objects.get(id=building_data["id"])
            except Building.DoesNotExist:
                self.building = None
        else:
            self.building = None

        # Pass 2: Resolve cross-references
        # Create lookup maps
        contract_by_id = {c.id: c for c in self.contracts}
        rental_unit_by_id = {ru.id: ru for ru in self.rental_units}

        # Resolve contract.rental_units from rental_unit_ids
        for contract_data in data.get("contracts", []):
            contract = contract_by_id.get(contract_data["id"])
            if contract:
                contract.rental_units = []
                for ru_id in contract_data.get("rental_unit_ids", []):
                    if ru_id in rental_unit_by_id:
                        contract.rental_units.append(rental_unit_by_id[ru_id])

        # Resolve rental_unit.assigned_contract_per_month from contract IDs
        for ru in self.rental_units:
            if ru.assigned_contract_per_month:
                resolved = {}
                for month_idx, contract_id in ru.assigned_contract_per_month.items():
                    if contract_id in contract_by_id:
                        resolved[month_idx] = contract_by_id[contract_id]
                ru.assigned_contract_per_month = resolved

        # Resolve contract.bill
        for contract_data in data.get("contracts", []):
            contract = contract_by_id.get(contract_data["id"])
            if contract:
                bill_data = contract_data.get("bill")
                if bill_data:
                    contract.bill = NkBill.from_json(contract, bill_data)

        # Update strom_total from costs if available
        for cost in self.costs:
            if cost.cost_type_id == "zev_stromallmend":
                self.strom_total = cost._building_totals
                break

    def export_json_data(self):
        data = self.to_json()
        filename = self.register_output_filename("data.json", "Rohdaten", "Rohdaten")
        with open(filename, "w") as f:
            json.dump(data, f, indent=2)

    # def get_costs(self):
    #    return self._costs.as_list()

    def load_saved_data(self):
        filename = f"{self.root}/data.json"
        with open(filename) as f:
            data = json.load(f)
        self.load_from_json(data)

    def load_previous_data(self):
        period_name = self.settings.get("Vorperiode:Bezeichnung", None)
        if period_name:
            filepath = self.settings.get("Vorperiode:Datei")
            if filepath:
                self.load_previous_period_data(filepath, period_key=period_name)

    def load_previous_period_data(self, filepath, period_key=None):
        """Load a JSON export file from a previous period into ``self.previous_data``.

        The data is stored under ``self.previous_data[period_key]`` so that
        multiple previous periods can be loaded and distinguished.

        Args:
            filepath: Path to the JSON export file.
            period_key: Key to use in ``self.previous_data``. If ``None``, the
                key is derived from the first date in the export.

        Returns:
            The ``period_key`` that was used.
        """
        with open(filepath) as f:
            data = json.load(f)

        version = data.get("version", 0)
        data = self._transform_previous_data(data, version)
        self._normalize_previous_data(data)

        if period_key is None:
            if "dates" in data and data["dates"]:
                period_key = data["dates"][0].get("start", "unknown")
            elif "start_year" in data and "start_month" in data:
                period_key = f"{data['start_year']}-{data['start_month']:02d}"
            else:
                period_key = "unknown"

        self.previous_data[period_key] = data
        return period_key

    def _normalize_previous_data(self, data):
        for contract in data.get("contracts", []):
            if contract.get("bill") and contract["bill"].get("rental_units_data"):
                contract["bill"]["rental_units_data"] = self._dict_key_to_int(
                    contract["bill"]["rental_units_data"]
                )

    @staticmethod
    def _dict_key_to_int(old: dict):
        new = {}
        for key, value in old.items():
            try:
                new[int(key)] = value
            except ValueError:
                new[key] = value
        return new

    def _transform_previous_data(self, data, version):
        """Transform previous period data from older export versions.

        Override or extend this method when a new ``EXPORT_VERSION`` is
        introduced that is not backwards-compatible.
        """
        if version == 0:
            return self._transform_v0_to_v1(data)
        return data

    def _transform_v0_to_v1(self, data):
        """Transform old report_nk.py export (version 0) to current format (version 1).

        The old format was produced by ``NebenkostenReportGenerator`` in
        ``report/report_nk.py``. It lacks a ``version`` field and uses
        different data structures for costs, objects, contracts, etc.
        """
        result = {"version": self.EXPORT_VERSION}

        # Simple scalar fields
        for key in ("start_year", "start_month"):
            if key in data:
                result[key] = data[key]

        # num_months: infer from dates if present, else default to 12
        if "dates" in data:
            result["num_months"] = len(data["dates"])
        else:
            result["num_months"] = 12

        # dates: convert datetime objects to ISO strings
        if "dates" in data:
            result["dates"] = []
            for d in data["dates"]:
                start = d.get("start")
                end = d.get("end")
                if hasattr(start, "isoformat"):
                    start = start.isoformat()
                if hasattr(end, "isoformat"):
                    end = end.isoformat()
                result["dates"].append({"start": start, "end": end})

        # objects -> rental_units
        old_objects = data.get("objects", [])
        object_name_to_id = {}
        result["rental_units"] = []
        for obj in old_objects:
            ru = self._transform_v0_object_to_rental_unit(obj)
            result["rental_units"].append(ru)
            object_name_to_id[obj.get("name")] = obj.get("id")

        # costs -> costs (with NkCostValueType structure)
        old_costs = data.get("costs", [])
        result["costs"] = []
        for cost in old_costs:
            result["costs"].append(self._transform_v0_cost_to_new(cost, object_name_to_id))

        # contracts -> contracts (dict to list)
        old_contracts = data.get("contracts", {})
        result["contracts"] = []
        for _c_id, contract in old_contracts.items():
            result["contracts"].append(self._transform_v0_contract_to_new(contract))

        # building: old format had building_id
        if "building_id" in data:
            result["building"] = {"id": data["building_id"], "name": None}
        else:
            result["building"] = None

        # Preserve unmappable old fields with OLD_ prefix
        unmappable = [
            "admin_fee_factor",
            "cost_indices",
            "monthly_weights",
            "sections",
            "section_weights",
            "korrektur_strom",
            "object_indices",
            "object_messung",
            "object_weights",
            "totals",
            "strom_total",
            "categories",
            "data_amount",
            "active_contracts",
            "virtual_contracts",
        ]
        for key in unmappable:
            if key in data:
                result[f"OLD_{key}"] = data[key]

        return result

    @staticmethod
    def _transform_v0_object_to_rental_unit(obj):
        """Map old object dict to new rental_unit dict."""
        section_name = obj.get("section")
        section_id = None
        if section_name:
            section_id = section_name.lower()

        return {
            "id": obj.get("id"),
            "name": obj.get("name"),
            "label": obj.get("label"),
            "section": ({"id": section_id, "name": section_name} if section_name else None),
            "building": None,
            "area": obj.get("area", 0.0),
            "volume": obj.get("volume", 0.0),
            "min_occupancy": obj.get("min_occupancy", 0),
            "rooms": obj.get("rooms", 0),
            "akonto": obj.get("akonto_obj", 0.0),
            "nk_pauschal": obj.get("nk_pauschal_obj", 0.0),
            "strom_pauschal": obj.get("strom_pauschal_obj", 0.0),
            "rent_net": obj.get("rent_net", 0.0),
            "contract_ids": obj.get("contracts", []),
            "is_allgemein": obj.get("allgemein", False),
            "is_virtual": obj.get("name", "") in ("0000", "9998", "9999"),
            "assigned_contract_per_month": {},
        }

    @staticmethod
    def _transform_v0_cost_to_new(cost, object_name_to_id):
        """Map old cost dict to new cost dict with NkCostValueType structure."""
        # Infer cost_type_id from old cost structure
        cost_type_id = None
        if "amount_from_objects" in cost:
            if "strom" in cost.get("name", "").lower():
                cost_type_id = "zev_stromallmend"
            elif "internet" in cost.get("name", "").lower():
                cost_type_id = "per_rental_unit"
            else:
                cost_type_id = "simple_total"
        elif "amount_meta" in cost:
            cost_type_id = "simple_total"  # Meta costs were simple totals
        elif "amount_data" in cost and "amount_factor" in cost:
            cost_type_id = "vewa"
        elif (
            "admin" in cost.get("name", "").lower() or "verwaltung" in cost.get("name", "").lower()
        ):
            cost_type_id = "admin_fee"
        elif cost.get("amount") is not None:
            cost_type_id = "simple_total"
        else:
            cost_type_id = "simple_total"

        new_cost = {
            "cost_type_id": cost_type_id,
            "name": cost.get("name"),
            "billing_group": cost.get("billing_group", cost.get("name")),
            "monthly_weights_key": cost.get("monthly_weights", "default"),
            "section_weights_key": cost.get("section_weights", "default"),
            "warnings": [],
            "total_values": {},
            "section_values": {},
            "rental_unit_values": {},
        }

        # Map cost_split to new value structure
        cost_split = cost.get("cost_split", {})
        if cost_split:
            # Total values
            total = cost_split.get("total", {})
            new_cost["total_values"] = NkReportGenerator._transform_v0_cost_split_to_values(total)

            # Section values
            sections = cost_split.get("sections", {})
            for sect_name, sect_data in sections.items():
                sect_id = sect_name.lower()
                new_cost["section_values"][sect_id] = (
                    NkReportGenerator._transform_v0_cost_split_to_values(sect_data)
                )

            # Object values -> rental_unit_values
            objects = cost_split.get("objects", {})
            for obj_name, obj_data in objects.items():
                ru_id = object_name_to_id.get(obj_name)
                if ru_id is not None:
                    new_cost["rental_unit_values"][ru_id] = (
                        NkReportGenerator._transform_v0_cost_split_to_values(obj_data)
                    )

        # Preserve old cost fields that don't map directly
        old_fields = [
            "category",
            "time_period",
            "amount",
            "amount_factor",
            "amount_data",
            "amount_from_objects",
            "amount_meta",
            "object_weights",
        ]
        for key in old_fields:
            if key in cost:
                new_cost[f"OLD_{key}"] = cost[key]

        return new_cost

    @staticmethod
    def _transform_v0_cost_split_to_values(split_data):
        """Convert old cost_split node to new NkCostValueType dict."""
        monthly = split_data.get("monthly", {})
        annual = split_data.get("annual", {})

        result = {}

        # COST -> amount
        monthly_amount = monthly.get("amount")
        annual_amount = annual.get("amount")
        if monthly_amount is not None or annual_amount is not None:
            result["COST"] = {
                "name": "Kosten",
                "unit": "CHF",
                "amount": annual_amount,
                "monthly_amounts": monthly_amount,
                "percent": None,
                "monthly_percent": None,
            }

        # WEIGHT -> weight
        monthly_weight = monthly.get("weight")
        annual_weight = annual.get("weight")
        if monthly_weight is not None or annual_weight is not None:
            result["WEIGHT"] = {
                "name": "Gewichtung",
                "unit": "",
                "amount": annual_weight,
                "monthly_amounts": monthly_weight,
                "percent": None,
                "monthly_percent": None,
            }

        # USAGE -> percent (old percent maps to usage in some contexts)
        monthly_percent = monthly.get("percent")
        annual_percent = annual.get("percent")
        if monthly_percent is not None or annual_percent is not None:
            result["USAGE"] = {
                "name": "Verbrauch",
                "unit": "",
                "amount": annual_percent,
                "monthly_amounts": monthly_percent,
                "percent": None,
                "monthly_percent": None,
            }

        return result

    def _transform_v0_contract_to_new(self, contract):
        """Map old contract dict to new contract dict."""
        date_start = contract.get("date")
        date_end = contract.get("date_end")
        period_start = contract.get("period_start")
        period_end = contract.get("period_end")
        billing_date_start = contract.get("billing_date_start")
        billing_date_end = contract.get("billing_date_end")

        # Convert datetime objects to ISO strings
        for key, value in list(locals().items()):
            if hasattr(value, "isoformat"):
                locals()[key] = value.isoformat()

        return {
            "id": int(contract.get("id", 0))
            if str(contract.get("id", "")).lstrip("-").isdigit()
            else contract.get("id"),
            "date_start": date_start.isoformat()
            if hasattr(date_start, "isoformat")
            else date_start,
            "date_end": date_end.isoformat() if hasattr(date_end, "isoformat") else date_end,
            "billing_period_start": (
                billing_date_start.isoformat()
                if hasattr(billing_date_start, "isoformat")
                else billing_date_start
            ),
            "billing_period_end": (
                billing_date_end.isoformat()
                if hasattr(billing_date_end, "isoformat")
                else billing_date_end
            ),
            "name": contract.get("virtual") if "virtual" in contract else None,
            "is_virtual": "virtual" in contract,
            "is_formal": contract.get("contact_formal") == "Sie",
            "akonto_paid": contract.get("akonto_billing", 0),
            "akonto_nominal_per_rental_unit": {},
            "rental_unit_ids": list(contract.get("objects", {}).keys()),
            "geno_contract_id": None,
            "address": None,
            "bill": self._reconstruct_v0_bill_data(contract),
        }

    def _reconstruct_v0_bill_data(self, contract: dict):
        """Reconstruct required bill data that is missing in the v0 JSON export"""
        rental_units_data = {}
        for obj in contract.get("objects", {}).values():
            ru_id = obj.get("unit", {}).get("id")
            if not ru_id:
                self.add_warning("Cannot reconstruct bill data for contract", contract)
                continue
            energy_data = {
                "Strom": {
                    "unit": obj.get("strom", {}).get("total", {}).get("kwh"),
                    "building": obj.get("strom_building", {}).get("total", {}).get("kwh"),
                },
                "Warmwasser": {
                    "unit": obj.get("costs", {})
                    .get("Fernwaerme_Warmwasser_Verbrauch", {})
                    .get("weight"),
                    "building": obj.get("costs", {})
                    .get("Fernwaerme_Warmwasser_Verbrauch", {})
                    .get("total_weight"),
                },
                "Heizung": {
                    "unit": obj.get("costs", {})
                    .get("Fernwaerme_Fussboden_Verbrauch", {})
                    .get("weight"),
                    "building": obj.get("costs", {})
                    .get("Fernwaerme_Fussboden_Verbrauch", {})
                    .get("total_weight"),
                },
            }
            rental_units_data[ru_id] = {"energy_consumption_data": energy_data}
        return {"rental_units_data": rental_units_data}

    def get_log_tail(self, lines=5):
        log = f"== Letzte {lines} Zeilen des Logs: ==\n"
        log += "\n".join(self.log[-lines:])
        return log

    def _get_settings_int(self, name: str, default: int | None = None) -> int:
        val = self.settings.get(name, default)
        if isinstance(val, (int, str)):
            return int(val)
        raise ValueError(f"Setting {name} needs to be an integer")
